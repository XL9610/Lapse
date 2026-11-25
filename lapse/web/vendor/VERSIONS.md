# Vendored front-end libraries

Production builds, copied unchanged from the npm packages through unpkg. Update only by replacing
a pinned file and its licence file together and editing this table. Nothing is loaded from the
network at run time.

| File | Package | Version | Source URL | SHA-256 |
| --- | --- | --- | --- | --- |
| `react.production.min.js` | react (UMD) | 18.3.1 | https://unpkg.com/react@18.3.1/umd/react.production.min.js | `d949f1c3687aedadcedac85261865f29b17cd273997e7f6b2bfc53b2f9d4c4dd` |
| `react-dom.production.min.js` | react-dom (UMD) | 18.3.1 | https://unpkg.com/react-dom@18.3.1/umd/react-dom.production.min.js | `35f4f974f4b2bcd44da73963347f8952e341f83909e4498227d4e26b98f66f0d` |
| `htm.umd.js` | htm (UMD) | 3.1.1 | https://unpkg.com/htm@3.1.1/dist/htm.umd.js | `7a31776e04bd4afde0d4308177d26f377716fcf7e4bd70be590746d6aa594f08` |
| `LICENSE-react.txt` | react (MIT) | 18.3.1 | https://unpkg.com/react@18.3.1/LICENSE | `52412d7bc7ce4157ea628bbaacb8829e0a9cb3c58f57f99176126bc8cf2bfc85` |
| `LICENSE-react-dom.txt` | react-dom (MIT) | 18.3.1 | https://unpkg.com/react-dom@18.3.1/LICENSE | `52412d7bc7ce4157ea628bbaacb8829e0a9cb3c58f57f99176126bc8cf2bfc85` |
| `LICENSE-htm.txt` | htm (Apache-2.0) | 3.1.1 | https://unpkg.com/htm@3.1.1/LICENSE | `740725f7252e750af735d0028cc534970772f513331e9f68150fede8fb3ce00f` |

React 19 ships no UMD build, so the 18.3.1 line is pinned. `react-dom.production.min.js` contains
XML namespace identifiers (`http://www.w3.org/...`) and an error-decoder URL as plain strings;
the page never fetches them.
