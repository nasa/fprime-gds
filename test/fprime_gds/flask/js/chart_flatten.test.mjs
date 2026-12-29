/**
 * chart_flatten.test.mjs:
 *
 * Unit tests for the chartable-path flattening of channel types, covering range and vector types. Run with:
 * node --test chart_flatten.test.mjs
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// Imported from its text, as Node 18 does not import a .js file outside of a package.json module directory as a module
const FLAT = new URL("../../../../src/fprime_gds/flask/static/addons/chart-display/modified-vendor/flat.js", import.meta.url);
const { flatten } = await import("data:text/javascript," + encodeURIComponent(await readFile(FLAT, "utf8")));

const U8 = {name: "U8Type"};
const RANGE = {name: "U8 in [0, 100]", BASE_TYPE: U8, LOWER_BOUND: [0, true], UPPER_BOUND: [100, true]};

test("arrays of ranges chart like arrays of the base type", () => {
    const plain = flatten({name: "A", LENGTH: 2, MEMBER_TYPE: U8}, {prefix: "C"});
    const ranged = flatten({name: "A", LENGTH: 2, MEMBER_TYPE: RANGE}, {prefix: "C"});
    assert.ok(plain.length > 0);
    assert.deepEqual(ranged, plain);
});

test("scalar ranges and range struct members chart", () => {
    assert.deepEqual(flatten(RANGE, {prefix: "C"}), flatten(U8, {prefix: "C"}));
    const struct = {name: "S", MEMBER_LIST: [["level", RANGE, "{}", ""]]};
    assert.ok(flatten(struct, {prefix: "C"}).length > 0);
});

test("vectors are not chartable", () => {
    assert.deepEqual(flatten({name: "V", MAX_SIZE: 3, MEMBER_TYPE: U8}, {prefix: "C"}), []);
});
