# Third-party licences

Runcify itself is released under the MIT licence (see [LICENSE](LICENSE)). It is built on free and open-source software, listed here with each package's own licence. All of them allow commercial use, including running a paid hosting service. Packages under copyleft licences (LGPL, MPL, EPL) are used as unmodified libraries.

This list was generated from the installed packages. When you add a dependency, check its licence and re-generate the list.

## Backend (Python)

| Package | Version | Licence |
|---|---|---|
| amqp | 5.3.1 | BSD |
| asgiref | 3.12.1 | BSD-3-Clause |
| asyncssh | 2.24.0 | EPL-2.0 or GPL-2.0-or-later (used under EPL-2.0) |
| billiard | 4.2.4 | BSD |
| boto3 | 1.35.99 | Apache License 2.0 |
| celery | 5.6.3 | BSD-3-Clause |
| certifi | 2026.7.22 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| charset-normalizer | 3.5.1 | MIT |
| click | 8.5.0 | BSD-3-Clause |
| click-didyoumean | 0.3.1 | MIT |
| click-plugins | 1.1.1.2 | New BSD |
| click-repl | 0.3.0 | MIT |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause |
| Django | 6.1.1 | BSD-3-Clause |
| django-cors-headers | 4.9.0 | MIT |
| django-encrypted-model-fields | 0.6.5 | MIT |
| django-unfold | 0.105.0 | MIT |
| djangorestframework | 3.18.1 | BSD-3-Clause |
| djangorestframework_simplejwt | 5.5.1 | MIT |
| docker | 7.2.0 | Apache-2.0 |
| idna | 3.19 | BSD-3-Clause |
| kombu | 5.6.2 | BSD-3-Clause |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pillow | 13.0.0 | MIT-CMU |
| pillow | 13.0.0 | MIT-CMU |
| prompt_toolkit | 3.0.53 | BSD License |
| psycopg | 3.3.5 | LGPL-3.0-only |
| psycopg-binary | 3.3.5 | LGPL-3.0-only |
| pycparser | 3.0 | BSD-3-Clause |
| PyJWT | 2.13.0 | MIT |
| PyOTP | 2.12.5 | MIT |
| python-dateutil | 2.9.0.post0 | Apache-2.0 or BSD-3-Clause |
| python-decouple | 3.8 | MIT |
| qrcode | 8.3.1 | BSD-3-Clause |
| redis | 8.1.0 | MIT |
| reportlab | 5.1.3 | BSD License |
| requests | 2.34.2 | Apache-2.0 |
| six | 1.17.0 | MIT |
| sqlparse | 0.6.0 | BSD License |
| stripe | 15.6.1 | MIT License |
| typing_extensions | 4.16.0 | PSF-2.0 |
| tzdata | 2026.3 | Apache-2.0 |
| tzlocal | 5.4.4 | MIT |
| urllib3 | 2.7.0 | MIT |
| vine | 5.1.0 | BSD |
| wcwidth | 0.8.3 | MIT |
| websockets | 17.1 | BSD-3-Clause |

## Web app (JavaScript)

| Package | Version | Licence | Used for |
|---|---|---|---|
| @xterm/addon-fit | 0.11.0 | MIT | runs in the browser |
| @xterm/xterm | 6.0.0 | MIT | runs in the browser |
| lucide-react | 1.43.0 | ISC | runs in the browser |
| react | 19.2.8 | MIT | runs in the browser |
| react-dom | 19.2.8 | MIT | runs in the browser |
| react-router-dom | 7.18.3 | MIT | runs in the browser |
| @types/node | 24.13.3 | MIT | build and test |
| @types/react | 19.2.18 | MIT | build and test |
| @types/react-dom | 19.2.7 | MIT | build and test |
| @vitejs/plugin-react | 6.1.1 | MIT | build and test |
| oxlint | 1.82.0 | MIT | build and test |
| typescript | 6.0.3 | Apache-2.0 | build and test |
| vite | 8.2.2 | MIT | build and test |

## Software you run alongside it

Docker (Apache-2.0), Traefik (MIT), PostgreSQL (PostgreSQL licence), Valkey (BSD-3-Clause), Prometheus (Apache-2.0) and Alertmanager (Apache-2.0). Odoo Community is LGPL-3.0; Odoo Enterprise is proprietary and needs the customer's own Odoo subscription. Runcify never ships Enterprise code.

## Fonts and icons

Icons come from lucide-react (ISC). Fonts are served from the system or from the font files you add under `frontend/public`; check the licence of any font you add.
