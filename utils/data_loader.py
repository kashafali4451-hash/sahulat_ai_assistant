"""Dataset loader for the official Sahulat Data Pack clean CSV, JSON, Excel, and MD files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = _PROJECT_ROOT / "data"


def get_data_dir(data_dir: Path | str | None = None) -> Path:
    """Resolve the path to the Sahulat clean data directory."""
    return Path(data_dir) if data_dir else DEFAULT_DATA_DIR


def load_customers_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean customers.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "customers.csv")


def load_services_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean services.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "services.csv")


def load_providers_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean providers.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "providers.csv")


def load_providers_json(data_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """Load clean providers.json with merged service price ranges."""
    with open(get_data_dir(data_dir) / "providers.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_provider_availability_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean provider_availability.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "provider_availability.csv")


def load_bookings_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean bookings.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "bookings.csv")


def load_payments_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean payments.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "payments.csv")


def load_reviews_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean reviews.csv."""
    return pd.read_csv(get_data_dir(data_dir) / "reviews.csv")


def load_customer_requests_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean customer_requests.xlsx."""
    return pd.read_excel(get_data_dir(data_dir) / "customer_requests.xlsx")


def load_bookings_lookup_df(data_dir: Path | str | None = None) -> pd.DataFrame:
    """Load clean bookings_lookup.xlsx."""
    return pd.read_excel(get_data_dir(data_dir) / "bookings_lookup.xlsx")


def load_policies_markdown(data_dir: Path | str | None = None) -> str:
    """Load raw markdown text from sahulat_policies_faq.md."""
    return (get_data_dir(data_dir) / "sahulat_policies_faq.md").read_text(encoding="utf-8")


def load_policy_sections(data_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """Parse sahulat_policies_faq.md into structured sections with bullets."""
    raw = load_policies_markdown(data_dir)
    sections: list[dict[str, Any]] = []
    current_title = "General"
    current_lines: list[str] = []

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            if current_lines:
                sections.append(
                    {
                        "section": current_title,
                        "bullets": list(current_lines),
                        "text": "\n".join(current_lines),
                    }
                )
            current_title = stripped[3:].strip()
            current_lines = []
        elif stripped.startswith("- "):
            current_lines.append(stripped[2:].strip())

    if current_lines:
        sections.append(
            {
                "section": current_title,
                "bullets": list(current_lines),
                "text": "\n".join(current_lines),
            }
        )
    return sections
