/**
 * validate_random.test.mjs:
 *
 * Randomized tests of the command input validation of range and vector types. The seed is new for each run and is part
 * of each failure. Set FPRIME_GDS_TEST_SEED to that value to repeat the run. Run with:
 * node --test validate_random.test.mjs
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { SaferParser } from "../../../../src/fprime_gds/flask/static/js/json.js";
import { validate_input } from "../../../../src/fprime_gds/flask/static/js/validate.js";

const SEED = Number(process.env.FPRIME_GDS_TEST_SEED || Math.floor(Math.random() * 2 ** 32)) >>> 0;
const ROUNDS = 500;

let state = SEED;
/** Random number in [0, 1), from the mulberry32 generator as Math.random cannot be seeded */
function random() {
    state = (state + 0x6D2B79F5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
}
const pick = (items) => items[Math.floor(random() * items.length)];
const random_int = (minimum, maximum) => minimum + Math.floor(random() * (maximum - minimum + 1));
/** Random 64-bit value limited to the interval, both ends included */
function random_big(minimum, maximum) {
    let bits = (BigInt(random_int(0, 2 ** 32 - 1)) << 32n) | BigInt(random_int(0, 2 ** 32 - 1));
    return minimum + bits % (maximum - minimum + 1n);
}

/**
 * Random range type as the server sends it, with its first and last value and the step between values. Floating point
 * bounds are small multiples of 1/8 or of 2^57, which F32 and F64 both hold exactly. The latter are sent as integers.
 */
function random_range() {
    let float = random() < 0.3;
    let size = float ? pick([32, 64]) : pick([8, 16, 32, 64]);
    let signed = !float && random() < 0.5;
    let base = (float ? "F" : (signed ? "I" : "U")) + size;
    let step = float ? pick([0.125, 2 ** 57]) : 1n;
    let minimum = float ? -1000 * step : (signed ? -(2n ** BigInt(size - 1)) : 0n);
    let maximum = float ? 1000 * step : 2n ** BigInt(signed ? size - 1 : size) - 1n;
    let draw = () => float ? random_int(-80, 80) * step : pick([minimum, maximum, random_big(minimum, maximum)]);
    let [lower, upper] = [draw(), draw()].sort((a, b) => (a < b) ? -1 : (a > b) ? 1 : 0);
    let bounds = [lower, upper].map((value) => (random() < 0.85) ? [value, random() < 0.5] : null);
    let first = bounds[0] ? (bounds[0][1] ? lower : lower + step) : minimum;
    let last = bounds[1] ? (bounds[1][1] ? upper : upper - step) : maximum;
    if (first > last) {
        return random_range();
    }
    // Parsed from text as in the browser: a 64-bit bound must not lose digits on the way to the validation
    // The server writes every digit of a whole number, where JavaScript rounds the digits of a large one
    let digits = (value) => Number.isInteger(value) ? BigInt(value) : value;
    let text = bounds.map((bound) => bound ? `[${digits(bound[0])}, ${bound[1]}]` : "null");
    let type = SaferParser.parse(`{"name": "${base} range", "BASE_TYPE": {"name": "${base}Type"},
        "LOWER_BOUND": ${text[0]}, "UPPER_BOUND": ${text[1]}}`);
    return {type, first, last, step, bounds};
}

const argument = (type, value) => ({name: "arg", type, value, error: ""});
/** Failure text that is enough to repeat the run */
const describe = (range, value) => `seed ${SEED}: ${value} for ${range.type.name} from ${range.first} to ${range.last}`;

test("ranges accept their first and last value and nothing past them", () => {
    for (let round = 0; round < ROUNDS; round++) {
        let range = random_range();
        for (let value of [range.first, range.last]) {
            let input = argument(range.type, value.toString());
            assert.equal(validate_input(input), true, describe(range, value));
            assert.equal(input.error, "", describe(range, value));
        }
        for (let [bound, value] of [[range.bounds[0], range.first - range.step], [range.bounds[1], range.last + range.step]]) {
            if (bound) {
                let input = argument(range.type, value.toString());
                assert.equal(validate_input(input), false, describe(range, value));
                assert.notEqual(input.error, "", describe(range, value));
            }
        }
    }
});

test("a 64-bit bound that a number prints but does not hold keeps all of its digits", () => {
    // The number 223819266005184130 is stored as 223819266005184128
    let type = SaferParser.parse(`{"name": "U64 range", "BASE_TYPE": {"name": "U64Type"}, "LOWER_BOUND": null,
        "UPPER_BOUND": [223819266005184130, true]}`);
    assert.equal(validate_input(argument(type, "223819266005184130")), true);
    assert.equal(validate_input(argument(type, "223819266005184131")), false);
});

test("F32 bounds and values compare at single precision, F64 ones at double precision", () => {
    // The value is 0.1 rounded to single precision: just above 0.1, and equal to it only as F32
    for (let [name, expected] of [["F32Type", true], ["F64Type", false]]) {
        let type = {name: "range", BASE_TYPE: {name}, LOWER_BOUND: null, UPPER_BOUND: [0.1, true]};
        assert.equal(validate_input(argument(type, "0.10000000149011612")), expected, name);
    }
});

test("vectors report exactly the members that are out of range, and a size above the maximum", () => {
    for (let round = 0; round < ROUNDS; round++) {
        let range = random_range();
        let outside = range.bounds[0] ? range.first - range.step : range.bounds[1] ? range.last + range.step : null;
        let maximum = random_int(0, 5);
        let size = random_int(0, 7);
        let broken = Array.from({length: size}, () => outside !== null && random() < 0.3);
        let members = broken.map((is_broken) =>
            argument(range.type, (is_broken ? outside : pick([range.first, range.last])).toString()));
        let vector = argument({name: "Vector", MAX_SIZE: maximum, MEMBER_TYPE: range.type}, members);
        // Held by a struct: a problem in the vector is also a problem of the struct
        let holder = argument({name: "Holder", MEMBER_LIST: [["values", vector.type, "{}", ""]]}, {values: vector});

        let message = `${describe(range, members.map((member) => member.value))}, maximum size ${maximum}`;
        assert.equal(Boolean(validate_input(holder)), size <= maximum && !broken.includes(true), message);
        assert.deepEqual(members.map((member) => member.error !== ""), broken, message);
        assert.equal(vector.error.includes(`at most ${maximum} members`), size > maximum, message);
    }
});
