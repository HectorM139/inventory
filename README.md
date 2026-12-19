# HM Inventory

![CI](https://github.com/HectorM139/inventory/actions/workflows/ci.yml/badge.svg)

A full-stack inventory and order management application
built for modular construction products.

## Features

- Inventory creation, modification and deletion
- Search, filtering and sorting
- Preset bill of materials
- Stack-based undo operations
- Persistent FIFO order processing
- SQLite database
- REST API
- Authentication
- Automated testing and continuous integration

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript |
| Backend | Python, Flask |
| Database | SQLite |
| Deployment | Docker, Gunicorn |
| Cloud | AWS Lightsail |
| Reverse Proxy | Caddy |
| CI | GitHub Actions |
| Testing | Python unittest |

## Architecture

```mermaid
flowchart TD
    A[Browser] --> B[Caddy HTTPS]
    B --> C[Gunicorn / Flask REST API]
    C --> D[Inventory and Order Logic]
    D --> E[(SQLite Database)]
```

The application runs inside a Docker container on AWS
Lightsail, with persistent database storage.

## Data Structures

- Dictionaries for inventory management
- Stack for undo history
- FIFO queue for customer orders
- Lists for product recipes

## Run Locally

```sh
git clone https://github.com/HectorM139/inventory.git
cd inventory
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
flask --app api run --port 5001
```

## Automated Testing

```sh
python -m unittest discover -v
```

GitHub Actions automatically runs tests on code changes.

## Live Application

https://inventory.hmrobotics.co

Authentication required.

## Author

Hector Moreno — Computer Engineering

https://hmrobotics.co
