"""Trwałe przechowywanie planów: Supabase albo plik lokalny."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Protocol

import requests
import streamlit as st

SavedDays = list[dict[str, Any]]
TABLE = "saved_plans"
TIMEOUT_S = 10
_FILE_LOCK = threading.Lock()  # Streamlit obsługuje sesje w osobnych wątkach


class PlanExistsError(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"Plan „{name}” już istnieje. Podaj inną nazwę.")


class PlanStorage(Protocol):
    def names(self) -> list[str]:
        """Nazwy planów, od ostatnio dodanego."""

    def get(self, name: str) -> SavedDays | None: ...

    def put(self, name: str, days: SavedDays, overwrite: bool) -> None: ...


class FileStorage:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, SavedDays]:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f"Plik {self.path.name} jest uszkodzony.") from error
        if not isinstance(data, dict):
            raise ValueError(f"Plik {self.path.name} ma nieprawidłowy format.")
        return data

    def names(self) -> list[str]:
        return list(reversed(self._read()))

    def get(self, name: str) -> SavedDays | None:
        return self._read().get(name)

    def put(self, name: str, days: SavedDays, overwrite: bool) -> None:
        with _FILE_LOCK:
            plans = self._read()
            if name in plans and not overwrite:
                raise PlanExistsError(name)
            plans[name] = days
            # Zapis przez plik tymczasowy: przerwany nie uszkodzi istniejących planów.
            temporary = self.path.with_name(self.path.name + ".tmp")
            temporary.write_text(json.dumps(plans, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, self.path)


class SupabaseStorage:
    """Tabela `saved_plans` (patrz supabase_setup.sql) przez REST API Supabase."""

    def __init__(self, url: str, key: str) -> None:
        base = url.strip().rstrip("/").removesuffix("/rest/v1")
        self.endpoint = f"{base}/rest/v1/{TABLE}"
        key = key.strip()
        self.headers = {"apikey": key}
        if key.startswith("eyJ"):  # starsze klucze (JWT) wymagają też tego nagłówka
            self.headers["Authorization"] = f"Bearer {key}"

    def _request(
        self, method: str, params: dict[str, str], prefer: str = "", body: Any = None
    ) -> requests.Response:
        headers = {**self.headers, **({"Prefer": prefer} if prefer else {})}
        try:
            response = requests.request(
                method, self.endpoint, params=params, headers=headers, json=body, timeout=TIMEOUT_S
            )
        except requests.RequestException as error:
            raise ValueError("Brak połączenia z bazą Supabase. Sprawdź adres w Secrets.") from error
        if response.status_code in (401, 403):
            raise ValueError("Supabase odrzucił klucz. Sprawdź „key” w Secrets.")
        if response.status_code == 404:
            raise ValueError("W Supabase nie ma tabeli saved_plans. Uruchom supabase_setup.sql.")
        if not response.ok and response.status_code != 409:
            raise ValueError(f"Błąd bazy Supabase (kod {response.status_code}).")
        return response

    def names(self) -> list[str]:
        rows = self._request("GET", {"select": "name", "order": "created_at.desc"}).json()
        return [row["name"] for row in rows]

    def get(self, name: str) -> SavedDays | None:
        rows = self._request("GET", {"select": "days", "name": f"eq.{name}"}).json()
        return rows[0]["days"] if rows else None

    def put(self, name: str, days: SavedDays, overwrite: bool) -> None:
        params, prefer = {}, "return=minimal"
        if overwrite:
            params, prefer = {"on_conflict": "name"}, f"{prefer},resolution=merge-duplicates"
        response = self._request("POST", params, prefer, {"name": name, "days": days})
        if response.status_code == 409:
            raise PlanExistsError(name)


def read_supabase_settings() -> dict[str, str] | None:
    """Sekcja [supabase] z Secrets albo None, gdy jej nie ma."""
    try:
        section = st.secrets["supabase"]
    except (KeyError, FileNotFoundError):
        return None
    if not section.get("url") or not section.get("key"):
        raise ValueError("W Secrets, w sekcji [supabase], potrzebne są pola url i key.")
    return {"url": section["url"], "key": section["key"]}


def default_storage(path: Path) -> PlanStorage:
    settings = read_supabase_settings()
    return SupabaseStorage(**settings) if settings else FileStorage(path)
