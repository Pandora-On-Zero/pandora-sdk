# Contributing

Thank you for helping. Before a pull request can be merged, everyone who wrote part of it
must have signed the Pandora-On-Zero Contributor License Agreement ([CLA.md](CLA.md)). It
lets Pandora-On-Zero license the project, your contribution included, under its licence and
under separate commercial terms.

Signing takes one comment: on your first pull request a bot asks you to sign, and you reply
with

> I have read the CLA Document and I hereby sign the CLA

You sign once; it covers all your contributions.

## Every protocol operation in every client

A client speaks the whole protocol: each request and stream in
[PROTOCOL.md](PROTOCOL.md) has its call in every client here. A change to the
protocol changes `PROTOCOL.md` and each client in the same pull request.

## Tests

The Python client: `cd python`, `pip install -e ".[dev]"`, `pytest` and
`ruff check src tests ../examples`.
