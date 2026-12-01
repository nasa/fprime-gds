# Security Policy

## Intended Use

The F´ GDS is a development and test tool. It is designed to run on a developer's machine or on a
trusted, isolated lab network, next to the F´ deployment it talks to. It is not designed to be a
production or mission operations ground system.

By design, the GDS has no authentication, authorization, or encryption. Anyone who can reach its
network ports (the web GUI, the communication adapter, and the internal transport) can view
telemetry, send commands, and uplink or downlink files. Keeping those ports away from untrusted
users and networks is the responsibility of the person running the GDS. Projects that need access
control should put the GDS behind their own controls or use a ground system built for operations.

Note that some services listen on all network interfaces by default (for example the `ip`
communication adapter, `--ip-address 0.0.0.0`). Restrict them with the address options or a
firewall when working on a shared network.

## What Is a Vulnerability

Not considered vulnerabilities:

- Missing authentication, authorization, encryption, or rate limiting on any GDS interface.
- Anything that requires network access to the GDS ports, or that a user with access to the GDS
  can already do through its normal features (sending commands, uplinking files, and so on).
- Issues that only arise when the GDS is exposed to an untrusted network.

Considered vulnerabilities, and welcome as reports:

- A defect that harms the machine running the GDS within its intended use, for example malformed
  data from a deployment, dictionary, or downlinked file that leads to code execution or to
  reading or writing files outside the expected directories.
- A web page the user visits being able to drive a GDS running on their own machine.
- Vulnerable dependencies that are reachable within the intended use.

## Reporting

For general defects, please submit a [Bug Report](https://github.com/nasa/fprime/issues/new/choose).

To report a vulnerability, please use the
[vulnerability report form](https://github.com/nasa/fprime-gds/security/advisories/new).

If you are using AI tools to assist with your reporting, we require that you disclose this in your
report. Please review the [AI policy](https://github.com/nasa/fprime/blob/devel/AI_POLICY.md).
