# Security

## Signatures

Starting with uproot 0.14.1, release artifacts have detached signatures in the following formats.

See the `security` submodule and Max Grossmann’s [security page](https://max.pm/security/) for more information.

### `*.sig`

This file should, as of release 0.14.1, contain two OpenPGP signatures. One “classical” OpenPGP v4 signature made with the key with this fingerprint:

    A09A92FC5015EE861A7098511999861C1636BA9B

[Download](https://max.pm/1636BA9B.asc)

And one more modern OpenPGP v6 signature made with this key:

    C1E8235A94BE2427043C08EEF79F9481E44A587ACC5B0D2631BE34C3A8B949BC

[Download](https://max.pm/C1E8235A94BE2427.asc)

As of 2026, not all OpenPGP software can verify the second signature. [Sequoia](https://sequoia-pgp.org/) is able to verify both.

### `*.slhdsa` (used to be `*.botansigh`)

Verify these SLH-DSA signatures with [slhdsa-cli](https://github.com/mrpg/slhdsa-cli) using the public key below.

```
-----BEGIN PUBLIC KEY-----
MFAwCwYJYIZIAWUDBAMeA0EAks5RsTEMylbCeYJRzeQPqmW1TT+p36zmngbr5PMH
RzqAOp5v9cKZcrWaipZmJ7INuggKhboBdKKaXKOe7aydOg==
-----END PUBLIC KEY-----
```

## Security vulnerabilities

If you believe you have found a security vulnerability in *uproot*, please report it privately rather than opening a public issue.

Please contact Max Grossmann using one of the methods listed [here](https://max.pm/contact/).

For sensitive reports, please encrypt with OpenPGP. If you don’t have a local OpenPGP setup, an in-browser tool to encrypt messages to this key is available [here](https://max.pm/contact/#encrypt).

Suitable public keys are listed above and available from Max Grossmann’s [security page](https://max.pm/security/). The `security` submodule in here contains these keys, too, as well as further information.
