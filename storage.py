"""Trwałe przechowywanie planów i dziennika: Supabase albo pliki lokalne."""

from __future__ import annotations

import json
import os
import threading
from datetime import date
from pathlib import Path
from typing import Any, Protocol

import requests
import streamlit as st

SavedDays = list[dict[str, Any]]
TIMEOUT_S = 10
DIARY_PATH = Path(__file__).parent / "diary.json"
_FILE_LOCK = threading.Lock()  # Streamlit obsługuje sesje w osobnych wątkach


class PlanExistsError(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"Plan „{name}” już istnieje. Podaj inną nazwę.")


class PlanStorage(Protocol):
    def names(self) -> list[str]:
        """Nazwy planów, od ostatnio dodanego."""

    def get(self, name: str) -> SavedDays | None: ...

    def put(self, name: str, days: SavedDays, overwrite: bool) -> None: ...


class DiaryStorage(Protocol):
    def get(self, start: date, end: date) -> dict[str, Any]:
        """Dni z zakresu (włącznie): data ISO -> dzień."""

    def put(self, days: dict[str, Any]) -> None:
        """Zapisuje lub nadpisuje podane dni."""


class JsonFile:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f"Plik {self.path.name} jest uszkodzony.") from error
        if not isinstance(data, dict):
            raise ValueError(f"Plik {self.path.name} ma nieprawidłowy format.")
        return data

    def _write(self, data: dict[str, Any]) -> None:
        # Zapis przez plik tymczasowy: przerwany nie uszkodzi istniejących danych.
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)


class FileStorage(JsonFile):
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
            self._write(plans)


class FileDiary(JsonFile):
    def get(self, start: date, end: date) -> dict[str, Any]:
        first, last = start.isoformat(), end.isoformat()
        return {day: data for day, data in self._read().items() if first <= day <= last}

    def put(self, days: dict[str, Any]) -> None:
        with _FILE_LOCK:
            self._write(dict(sorted({**self._read(), **days}.items())))


class SupabaseTable:
    """Tabela (patrz supabase_setup.sql) dostępna przez REST API Supabase."""

    table: str

    def __init__(self, url: str, key: str) -> None:
        base = url.strip().rstrip("/").removesuffix("/rest/v1")
        self.endpoint = f"{base}/rest/v1/{self.table}"
        key = key.strip()
        self.headers = {"apikey": key}
        if key.startswith("eyJ"):  # starsze klucze (JWT) wymagają też tego nagłówka
            self.headers["Authorization"] = f"Bearer {key}"

    def _request(
        self, method: str, params: dict[str, Any], prefer: str = "", body: Any = None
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
            raise ValueError(f"W Supabase nie ma tabeli {self.table}. Uruchom supabase_setup.sql.")
        if not response.ok and response.status_code != 409:
            raise ValueError(f"Błąd bazy Supabase (kod {response.status_code}).")
        return response


class SupabaseStorage(SupabaseTable):
    table = "saved_plans"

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


class SupabaseDiary(SupabaseTable):
    table = "diary_days"

    def get(self, start: date, end: date) -> dict[str, Any]:
        params = {"select": "day,data", "day": [f"gte.{start}", f"lte.{end}"], "order": "day"}
        return {row["day"]: row["data"] for row in self._request("GET", params).json()}

    def put(self, days: dict[str, Any]) -> None:
        rows = [{"day": day, "data": data} for day, data in days.items()]
        prefer = "return=minimal,resolution=merge-duplicates"
        self._request("POST", {"on_conflict": "day"}, prefer, rows)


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


def diary_storage() -> DiaryStorage:
    settings = read_supabase_settings()
    return SupabaseDiary(**settings) if settings else FileDiary(DIARY_PATH)
