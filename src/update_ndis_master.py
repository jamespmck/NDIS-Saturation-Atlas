from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

from . import config


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_NDIA_DIR = config.RAW_DIR / "ndia"
CANONICAL_OUTPUT = config.DATA_DIR / "published" / "master_ndis_service_area_quarter.csv"
COMPATIBILITY_OUTPUTS = [
    config.DATA_DIR / "published" / "master_ndis_service_area_quarter_all_available.csv",
    config.DATA_DIR / "published" / "master_ndis_service_area_quarter_all_available_benchmarked.csv",
    config.DATA_DIR / "published" / "master_ndis_service_area_quarter_all_available_scoped.csv",
]
SEED_MASTER = COMPATIBILITY_OUTPUTS[-1]

PARTICIPANT_DATA_URL = "https://dataresearch.ndis.gov.au/datasets/participant-datasets"
PAYMENTS_DATA_URL = "https://dataresearch.ndis.gov.au/datasets/payments-datasets"
PROVIDER_DATA_URL = "https://dataresearch.ndis.gov.au/datasets/provider-datasets"

BASELINE_QUARTER = "FY2023-24 Q4"
EXCLUDED_AREAS = {"Other", "Missing", "Region_Missing", "State_Missing", "nan", "None", ""}
MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

# Publication dates are distinct from the quarter reference date.  Add only
# dates verified on the official NDIA page; unknown dates remain missing.
KNOWN_PUBLICATION_DATES = {
    date(2026, 6, 30): "2026-09-14",
    date(2026, 9, 30): "2026-11-16",
}


@dataclass(frozen=True)
class SourceFamily:
    name: str
    page_url: str
    label_pattern: re.Pattern[str]


SOURCE_FAMILIES = (
    SourceFamily(
        "participant_plan_budgets",
        PARTICIPANT_DATA_URL,
        re.compile(r"^Participant numbers and plan budgets data .+20\d{2}", re.IGNORECASE),
    ),
    SourceFamily(
        "plan_utilisation",
        PARTICIPANT_DATA_URL,
        re.compile(r"^Utilisation of Plan budgets data .+20\d{2}", re.IGNORECASE),
    ),
    SourceFamily(
        "payments",
        PAYMENTS_DATA_URL,
        re.compile(r"^Payments data .+20\d{2}", re.IGNORECASE),
    ),
    SourceFamily(
        "active_providers",
        PROVIDER_DATA_URL,
        re.compile(r"^Active providers data as at .+20\d{2}", re.IGNORECASE),
    ),
)

METRIC_SOURCE_FAMILIES = {
    'funded_plans_count': 'participant_plan_budgets',
    'mean_plan_funding': 'participant_plan_budgets',
    'mean_plan_utilisation': 'plan_utilisation',
    'service_area_payment_amount': 'payments',
    'active_provider_count_quarter': 'active_providers',
}


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        self._href = dict(attrs).get("href")
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            text = re.sub(r"\s+", " ", " ".join(self._text)).strip()
            self.links.append((text, self._href))
            self._href = None
            self._text = []


def _request_bytes(url: str) -> bytes:
    request = Request(
        url,
        headers={
            "User-Agent": "NDIS-Saturation-Atlas/1.0 (+https://github.com/jamespmck/NDIS-Saturation-Atlas)",
            "Accept": "text/html,text/csv,application/octet-stream;q=0.9,*/*;q=0.8",
        },
    )
    with urlopen(request, timeout=120) as response:
        return response.read()


def _release_date_from_text(value: str) -> date | None:
    text = re.sub(r"\s+", " ", value).strip().lower()
    match = re.search(
        r"(?:(?P<day>\d{1,2})\s+)?(?P<month>january|february|march|april|may|june|july|august|september|october|november|december)\s+(?P<year>20\d{2})",
        text,
    )
    if not match:
        return None
    month = MONTHS[match.group("month")]
    year = int(match.group("year"))
    day = int(match.group("day") or {3: 31, 6: 30, 9: 30, 12: 31}.get(month, 1))
    return date(year, month, day)


def discover_official_sources(*, include_partial: bool = False, max_archive_pages: int = 12) -> dict[date, dict[str, str]]:
    """Discover quarterly CSV links from the official NDIA dataset pages."""

    pages: dict[str, list[tuple[str, str]]] = {}
    for page_url in sorted({family.page_url for family in SOURCE_FAMILIES}):
        parser = _LinkParser()
        parser.feed(_request_bytes(page_url).decode("utf-8", errors="replace"))
        pages[page_url] = parser.links

    # Follow only explicitly labelled official archive pages, with a hard bound.
    archives = []
    for page_url, links in list(pages.items()):
        for label, href in links:
            url = urljoin(page_url, href)
            if (re.search(r'previous|historical|archive', label, re.I)
                    and urlparse(url).hostname in {'dataresearch.ndis.gov.au', 'www.ndis.gov.au'}
                    and not re.search(r'\.(csv|zip|xlsx?|pdf)(?:\?|$)', url, re.I)
                    and url not in pages and url not in archives):
                archives.append(url)
    if len(archives) > max_archive_pages:
        raise RuntimeError('Official archive discovery exceeded max_archive_pages; narrow the source scope.')
    for page_url in archives:
        parser = _LinkParser()
        parser.feed(_request_bytes(page_url).decode('utf-8', errors='replace'))
        pages[page_url] = parser.links

    releases: dict[date, dict[str, str]] = {}
    for family in SOURCE_FAMILIES:
        for label, href in [item for links in pages.values() for item in links]:
            if not family.label_pattern.search(label):
                continue
            release_date = _release_date_from_text(label)
            if release_date is None:
                continue
            releases.setdefault(release_date, {})[family.name] = urljoin(family.page_url, href)

    required = {family.name for family in SOURCE_FAMILIES}
    return {release: links for release, links in releases.items() if include_partial or set(links) == required}


def _record_source_manifest(path: Path, family: str, reference_date: date, url: str | None = None,
                            *, retrieved_at: str | None = None, extra: dict | None = None) -> dict:
    manifest_path = path.with_suffix('.provenance.json')
    prior = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    # A retained file's filesystem time is not evidence of its retrieval time.
    same_bytes = prior.get('sha256') == checksum
    manifest = {**(prior if same_bytes else {}),
        'source_family': family, 'source_url': url or (prior.get('source_url') if same_bytes else None),
        'source_page': next(f.page_url for f in SOURCE_FAMILIES if f.name == family),
        'reference_period_end': reference_date.isoformat(),
        'retrieved_at_utc': retrieved_at or (prior.get('retrieved_at_utc') if same_bytes else None),
        'retrieval_status': 'recorded_at_download' if retrieved_at else ('retained_manifest' if same_bytes else 'retrieval_time_unverified'),
        'sha256': checksum, 'size_bytes': path.stat().st_size, 'file_name': path.name,
        **(extra or {}),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def _normalise_source_payload(payload: bytes, family: str) -> tuple[bytes, dict, str | None]:
    """Decode official XLSX files even when a download link advertises CSV."""
    if not payload.strip() or payload.lstrip().lower().startswith((b'<html', b'<!doctype')):
        raise ValueError(f'{family} download is empty or HTML, not tabular data')
    required = {
        'participant_plan_budgets': {'StateCd', 'SrvcDstrctNm', 'ActvPrtcpnt', 'AvgAnlsdCmtdSuppBdgt'},
        'plan_utilisation': {'StateCd', 'SrvcDstrctNm', 'suppclass', 'Utlstn'},
        'payments': {'SuppItemNmbr', 'RsdsInSrvcDstrctNm', 'PmtAmt'},
        'active_providers': {'StateCd', 'SrvcDstrctNm', 'PrvdrCnt'},
    }[family]
    if not payload.startswith(b'PK\x03\x04'):
        columns = set(pd.read_csv(io.BytesIO(payload), nrows=0).columns)
        if not required.issubset(columns):
            raise ValueError(f'{family} download does not contain the expected CSV schema')
        return payload, {'source_payload_format': 'csv', 'normalisation': 'none'}, None
    workbook = pd.ExcelFile(io.BytesIO(payload), engine='openpyxl')
    matches = []
    for sheet in workbook.sheet_names:
        preview = pd.read_excel(workbook, sheet_name=sheet, header=None, nrows=25)
        for row_number, row in preview.iterrows():
            if required.issubset(set(row.astype(str).str.strip())):
                matches.append((sheet, int(row_number)))
                break
    if len(matches) != 1:
        raise ValueError(f'{family} workbook requires exactly one matching data table; found {len(matches)}')
    sheet, header = matches[0]
    frame = pd.read_excel(workbook, sheet_name=sheet, header=header)
    frame.columns = frame.columns.astype(str).str.strip()
    metadata = {'source_payload_format': 'xlsx', 'worksheet': sheet, 'header_row_1based': header + 1,
                'normalisation': 'worksheet_to_csv'}
    if family == 'plan_utilisation':
        column = list(frame.columns).index('Utlstn') + 1
        sample_format = workbook.book[sheet].cell(row=header + 2, column=column).number_format
        if '%' in sample_format:
            numeric = pd.to_numeric(frame.Utlstn, errors='coerce')
            frame.loc[numeric.notna(), 'Utlstn'] = numeric.dropna() * 100
            metadata['normalised_utilisation_unit'] = 'percentage_points'
            metadata['normalisation'] += '; numeric_percentage_cells_times_100'
    return frame.to_csv(index=False, lineterminator='\n').encode('utf-8'), metadata, '.xlsx'


def _install_source_payload(payload: bytes, family: str, end: date, raw_dir: Path, url: str,
                             *, retrieved_at: str | None = None) -> Path:
    csv_payload, metadata, original_suffix = _normalise_source_payload(payload, family)
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f'{family}_{end.isoformat()}.csv'
    if original_suffix:
        original = path.with_suffix('.source' + original_suffix)
        original.write_bytes(payload)
        metadata.update(original_file_name=original.name, original_sha256=hashlib.sha256(payload).hexdigest())
    with tempfile.NamedTemporaryFile(dir=raw_dir, suffix='.part', delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(csv_payload)
    temporary.replace(path)
    _record_source_manifest(path, family, end, url, retrieved_at=retrieved_at, extra=metadata)
    return path


def download_historical_sources(raw_dir: Path = RAW_NDIA_DIR, *, from_quarter: str = BASELINE_QUARTER,
                                include_partial: bool = False, max_releases: int = 40) -> list[date]:
    start = _quarter_end_date(from_quarter)
    if start is None:
        raise ValueError('from_quarter must be a financial-quarter label such as FY2023-24 Q4')
    releases = discover_official_sources(include_partial=include_partial)
    selected = {end: links for end, links in releases.items() if start <= end.isoformat() <= date.today().isoformat()}
    if not selected:
        raise RuntimeError('No eligible official releases were discovered for the requested historical range.')
    if max_releases < 1 or len(selected) > max_releases:
        raise ValueError(f'Historical range contains {len(selected)} releases; max_releases={max_releases}.')
    raw_dir.mkdir(parents=True, exist_ok=True)
    for end, links in sorted(selected.items()):
        _download_release(end, links, raw_dir)
    return sorted(selected)


def _download_release(end: date, links: dict[str, str], raw_dir: Path) -> None:
    for family, url in links.items():
        path = raw_dir / f'{family}_{end.isoformat()}.csv'
        retrieved = None
        if not path.exists() or path.stat().st_size == 0:
            payload = _request_bytes(url)
            retrieved = datetime.now(timezone.utc).isoformat()
            _install_source_payload(payload, family, end, raw_dir, url, retrieved_at=retrieved)
        _record_source_manifest(path, family, end, url, retrieved_at=retrieved)


def download_latest_sources(raw_dir: Path = RAW_NDIA_DIR) -> date:
    """Download the latest quarter for which all four official sources exist."""

    releases = discover_official_sources()
    if not releases:
        raise RuntimeError("No complete NDIA quarterly release was found on the official dataset pages.")

    release_date = max(releases)
    raw_dir.mkdir(parents=True, exist_ok=True)
    _download_release(release_date, releases[release_date], raw_dir)

    return release_date


def _source_paths(raw_dir: Path, *, include_partial: bool = False) -> dict[date, dict[str, Path]]:
    releases: dict[date, dict[str, Path]] = {}
    pattern = re.compile(
        r"^(participant_plan_budgets|plan_utilisation|payments|active_providers)_(\d{4}-\d{2}-\d{2})\.csv$",
        re.IGNORECASE,
    )
    for path in raw_dir.glob("*.csv"):
        match = pattern.match(path.name)
        if not match:
            continue
        release = datetime.strptime(match.group(2), "%Y-%m-%d").date()
        releases.setdefault(release, {})[match.group(1).lower()] = path

    required = {family.name for family in SOURCE_FAMILIES}
    return {release: paths for release, paths in releases.items() if include_partial or set(paths) == required}


def _numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.astype("string")
        .str.replace(",", "", regex=False)
        .str.replace("$", "", regex=False)
        .str.replace("%", "", regex=False)
        .str.strip(),
        errors="coerce",
    )


def _require_columns(frame: pd.DataFrame, columns: set[str], source_name: str) -> None:
    missing = sorted(columns - set(frame.columns))
    if missing:
        raise ValueError(f"{source_name} is missing required columns: {', '.join(missing)}")


def _valid_area(value: object) -> bool:
    return str(value).strip() not in EXCLUDED_AREAS


def _normalise_area(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().replace({"ALL": "Australia"})


def _extract_plan(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, low_memory=False)
    required = {"StateCd", "SrvcDstrctNm", "DsbltyGrpNm", "AgeBnd", "SuppClass", "AvgAnlsdCmtdSuppBdgt", "ActvPrtcpnt"}
    _require_columns(frame, required, path.name)

    totals = frame.loc[
        frame["StateCd"].eq("ALL")
        & frame["DsbltyGrpNm"].eq("ALL")
        & frame["AgeBnd"].eq("ALL")
        & frame["SuppClass"].eq("ALL")
    ].copy()
    totals = totals.loc[totals["SrvcDstrctNm"].map(_valid_area)].copy()
    totals["ndis_service_area"] = _normalise_area(totals["SrvcDstrctNm"])
    totals["funded_plans_count"] = _numeric(totals["ActvPrtcpnt"])
    totals["mean_plan_funding"] = _numeric(totals["AvgAnlsdCmtdSuppBdgt"])

    state_rows = frame.loc[
        frame["StateCd"].ne("ALL")
        & frame["DsbltyGrpNm"].eq("ALL")
        & frame["AgeBnd"].eq("ALL")
        & frame["SuppClass"].eq("ALL")
        & frame["SrvcDstrctNm"].map(_valid_area)
        & frame["SrvcDstrctNm"].ne("ALL"),
        ["SrvcDstrctNm", "StateCd"],
    ].drop_duplicates("SrvcDstrctNm")
    state_map = state_rows.set_index("SrvcDstrctNm")["StateCd"]
    totals["state_acronym"] = totals["SrvcDstrctNm"].map(state_map).fillna("AU")
    return totals[["ndis_service_area", "state_acronym", "funded_plans_count", "mean_plan_funding"]]


def _extract_utilisation(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, low_memory=False)
    required = {"StateCd", "SrvcDstrctNm", "DsbltyGrpNm", "AgeBnd", "SILorSDA", "suppclass", "Utlstn"}
    _require_columns(frame, required, path.name)
    totals = frame.loc[
        frame["StateCd"].eq("ALL")
        & frame["DsbltyGrpNm"].eq("ALL")
        & frame["AgeBnd"].eq("ALL")
        & frame["SILorSDA"].eq("ALL")
        & frame["suppclass"].eq("ALL")
    ].copy()
    totals = totals.loc[totals["SrvcDstrctNm"].map(_valid_area)].copy()
    totals["ndis_service_area"] = _normalise_area(totals["SrvcDstrctNm"])
    totals["mean_plan_utilisation"] = _numeric(totals["Utlstn"])
    return totals[["ndis_service_area", "mean_plan_utilisation"]]


def _extract_payments(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, low_memory=False)
    required = {
        "SuppItemNmbr",
        "SuppCatNm",
        "RsdsInStateCd",
        "RsdsInSrvcDstrctNm",
        "NDISDsbltyGrpNm",
        "NDIAAgeBnd",
        "PmtAmt",
    }
    _require_columns(frame, required, path.name)
    item_rows = frame.loc[
        frame["SuppItemNmbr"].astype(str).ne("ALL")
        & frame["NDISDsbltyGrpNm"].eq("ALL")
        & frame["NDIAAgeBnd"].eq("ALL")
    ].copy()

    area_rows = item_rows.loc[
        item_rows["RsdsInSrvcDstrctNm"].ne("ALL")
        & item_rows["RsdsInSrvcDstrctNm"].map(_valid_area)
    ].copy()
    area_rows["ndis_service_area"] = _normalise_area(area_rows["RsdsInSrvcDstrctNm"])

    area_rows["payment"] = _numeric(area_rows["PmtAmt"])
    area_rows["payment_item_reported"] = area_rows["payment"].notna().astype(int)
    area_rows["payment_item_suppressed"] = area_rows["payment"].isna().astype(int)
    area_totals = (
        area_rows.groupby("ndis_service_area", as_index=False, dropna=False)
        .agg(
            service_area_payment_amount=("payment", lambda values: values.sum(min_count=1)),
            payment_item_rows_total=("payment", "size"),
            payment_item_rows_reported=("payment_item_reported", "sum"),
            payment_item_rows_suppressed=("payment_item_suppressed", "sum"),
        )
        .assign(
            payment_item_row_coverage=lambda data: data["payment_item_rows_reported"] / data["payment_item_rows_total"],
            payment_data_status=lambda data: np.where(
                data["payment_item_rows_suppressed"].gt(0),
                "lower_bound_suppressed_item_amounts",
                "no_suppressed_item_amounts_detected",
            ),
        )
    )

    # National support-class total rows are non-overlapping and preserve the
    # full published total.  Service-area aggregates are not published at this
    # grain, so their item sums remain explicitly flagged lower bounds.
    national_aggregate = frame.loc[
        frame["SuppItemNmbr"].astype(str).eq("ALL")
        & frame["SuppCatNm"].eq("ALL")
        & frame["NDISDsbltyGrpNm"].eq("ALL")
        & frame["NDIAAgeBnd"].eq("ALL")
        & frame["RsdsInStateCd"].eq("ALL")
        & frame["RsdsInSrvcDstrctNm"].eq("ALL")
    ].copy()
    national_values = _numeric(national_aggregate["PmtAmt"])
    if national_values.notna().any():
        national_total = pd.DataFrame([{
            "ndis_service_area": "Australia",
            "service_area_payment_amount": national_values.sum(min_count=1),
            "payment_item_rows_total": len(national_aggregate),
            "payment_item_rows_reported": int(national_values.notna().sum()),
            "payment_item_rows_suppressed": int(national_values.isna().sum()),
            "payment_item_row_coverage": float(national_values.notna().mean()),
            "payment_data_status": "official_support_class_aggregate",
        }])
    else:
        national_fallback = item_rows.loc[
            item_rows["RsdsInSrvcDstrctNm"].eq("ALL")
            & item_rows["RsdsInStateCd"].ne("ALL")
        ].copy()
        values = _numeric(national_fallback["PmtAmt"])
        national_total = pd.DataFrame([{
            "ndis_service_area": "Australia",
            "service_area_payment_amount": values.sum(min_count=1),
            "payment_item_rows_total": len(national_fallback),
            "payment_item_rows_reported": int(values.notna().sum()),
            "payment_item_rows_suppressed": int(values.isna().sum()),
            "payment_item_row_coverage": float(values.notna().mean()) if len(values) else np.nan,
            "payment_data_status": "national_item_sum_fallback_lower_bound",
        }])
    return pd.concat([national_total, area_totals], ignore_index=True)


def _extract_providers(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, low_memory=False)
    required = {"StateCd", "SrvcDstrctNm", "DsbltyGrpNm", "AgeBnd", "SuppClass", "PrvdrCnt"}
    _require_columns(frame, required, path.name)
    totals = frame.loc[
        frame["StateCd"].eq("ALL")
        & frame["DsbltyGrpNm"].eq("ALL")
        & frame["AgeBnd"].eq("ALL")
        & frame["SuppClass"].eq("ALL")
    ].copy()
    totals = totals.loc[totals["SrvcDstrctNm"].map(_valid_area)].copy()
    totals["ndis_service_area"] = _normalise_area(totals["SrvcDstrctNm"])
    totals["active_provider_count_quarter"] = _numeric(totals["PrvdrCnt"])
    return totals[["ndis_service_area", "active_provider_count_quarter"]]


def financial_quarter(release_date: date) -> tuple[str, str, int, int]:
    calendar_quarter = (release_date.month - 1) // 3 + 1
    fy_start = release_date.year - 1 if calendar_quarter in {1, 2} else release_date.year
    fy_quarter = {1: 3, 2: 4, 3: 1, 4: 2}[calendar_quarter]
    financial_year = f"FY{fy_start}-{str(fy_start + 1)[-2:]}"
    return financial_year, f"{financial_year} Q{fy_quarter}", release_date.year, calendar_quarter


def _build_release(release_date: date, paths: dict[str, Path]) -> pd.DataFrame:
    extractors = {'participant_plan_budgets': _extract_plan, 'plan_utilisation': _extract_utilisation,
                  'payments': _extract_payments, 'active_providers': _extract_providers}
    frames = []
    for family, path in paths.items():
        frames.append(extractors[family](path))
        _record_source_manifest(path, family, release_date)
    if not frames:
        raise ValueError('A release must have at least one retained official source.')
    out = frames[0]
    for frame in frames[1:]:
        out = out.merge(frame, on='ndis_service_area', how='outer', validate='one_to_one')
    if 'state_acronym' not in out:
        out['state_acronym'] = pd.NA
    out.loc[out.ndis_service_area.eq('Australia'), 'state_acronym'] = 'AU'
    for metric, family in METRIC_SOURCE_FAMILIES.items():
        if metric not in out:
            out[metric] = np.nan
        out[metric + '_source_status'] = np.where(
            out[metric].notna(), 'official_retained_csv',
            'unavailable_official_source_row' if family in paths else 'unavailable_source_family')
    for column in ['payment_item_rows_total', 'payment_item_rows_reported', 'payment_item_rows_suppressed', 'payment_item_row_coverage']:
        if column not in out:
            out[column] = np.nan
    if 'payment_data_status' not in out:
        out['payment_data_status'] = 'unavailable_source_family'

    financial_year, quarter, calendar_year, calendar_quarter = financial_quarter(release_date)
    out.insert(0, "quarter", quarter)
    out.insert(1, "quarter_end_date", release_date.isoformat())
    out.insert(2, "calendar_year", calendar_year)
    out.insert(3, "calendar_quarter", calendar_quarter)
    out.insert(4, "financial_year", financial_year)
    out.insert(5, "financial_year_quarter", int(quarter[-1]))
    out["geography_level"] = np.where(out["ndis_service_area"].eq("Australia"), "National", "NDIS service area")
    out["source_period_end_date"] = release_date.isoformat()
    out["source_release_date"] = KNOWN_PUBLICATION_DATES.get(release_date, pd.NA)
    out["source_status"] = ('Built from official NDIA quarterly CSVs' if len(paths) == len(SOURCE_FAMILIES)
                            else 'Partial official NDIA source families; inspect per-metric source status')
    return out


def _quarter_end_date(quarter: object) -> str | None:
    match = re.fullmatch(r"FY(\d{4})-(?:\d{2}|\d{4}) Q([1-4])", str(quarter).strip())
    if not match:
        return None
    fy_start = int(match.group(1))
    fy_quarter = int(match.group(2))
    year, month, day = {
        1: (fy_start, 9, 30),
        2: (fy_start, 12, 31),
        3: (fy_start + 1, 3, 31),
        4: (fy_start + 1, 6, 30),
    }[fy_quarter]
    return f"{year:04d}-{month:02d}-{day:02d}"


def _load_seed_master(path: Path = SEED_MASTER) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    source = pd.read_csv(path, low_memory=False)
    source = source.loc[source["ndis_service_area"].astype(str).map(_valid_area)].copy()
    out = pd.DataFrame()
    out["quarter"] = source["quarter"].astype(str)
    out["quarter_end_date"] = out["quarter"].map(_quarter_end_date)
    dates = pd.to_datetime(out["quarter_end_date"], errors="coerce")
    out["calendar_year"] = dates.dt.year
    out["calendar_quarter"] = dates.dt.quarter
    out["financial_year"] = out["quarter"].str.extract(r"^(FY\d{4}-\d{2})", expand=False)
    out["financial_year_quarter"] = pd.to_numeric(out["quarter"].str.extract(r"Q([1-4])", expand=False), errors="coerce")
    out["geography_level"] = np.where(source["ndis_service_area"].eq("ALL"), "National", "NDIS service area")
    out["ndis_service_area"] = source["ndis_service_area"].replace({"ALL": "Australia"})
    out["state_acronym"] = source.get("state_acronym", pd.Series(pd.NA, index=source.index)).replace({"National": "AU"})
    out.loc[out["ndis_service_area"].eq("Australia"), "state_acronym"] = "AU"
    out["remoteness_category"] = source.get("remoteness_category", pd.Series(pd.NA, index=source.index))
    out["population_2025_erp"] = _numeric(source["population_2025_erp"])
    out["funded_plans_count"] = _numeric(source["funded_plans_count"])
    out["mean_plan_funding"] = _numeric(source.get("mean_plan_funding", source.get("service_area_mean_plan_funding")))
    out["mean_plan_utilisation"] = _numeric(source.get("mean_plan_utilisation", source.get("service_area_mean_plan_utilisation")))
    out["service_area_payment_amount"] = _numeric(source.get("service_area_payment_amount", pd.Series(pd.NA, index=source.index)))
    out["active_provider_count_quarter"] = _numeric(source.get("active_provider_count_quarter", pd.Series(pd.NA, index=source.index)))
    out["source_period_end_date"] = out["quarter_end_date"]
    out["source_release_date"] = pd.NA
    out["payment_item_rows_total"] = pd.NA
    out["payment_item_rows_reported"] = pd.NA
    out["payment_item_rows_suppressed"] = pd.NA
    out["payment_item_row_coverage"] = pd.NA
    out["payment_data_status"] = "suppression_coverage_not_available_in_seed"
    out["source_status"] = "Seeded from existing curated master"
    for metric in METRIC_SOURCE_FAMILIES:
        out[metric + '_source_status'] = np.where(out[metric].notna(), 'inherited_seed_unverified', 'unavailable_in_seed')
    return out


def _add_context(frame: pd.DataFrame, population_context: pd.DataFrame | None = None) -> pd.DataFrame:
    from .ndis_population import audit_population_context, merge_audited_population, rebuild_population_context
    from .ndis_remoteness import ensure_remoteness_context

    retained = pd.read_csv(config.SERVICE_AREA_CONTEXT_SOURCE, low_memory=False)
    context = population_context if population_context is not None else retained
    lga_population = pd.read_csv(config.LGA_POPULATION_SOURCE, low_memory=False)
    audit_fields = {'population_denominator_status', 'population_match_coverage', 'population_audit_note', 'original_population_2025_erp'}
    mapping_path = RAW_NDIA_DIR / 'service_district_to_lga_2021.csv'
    reference_path = PROJECT_ROOT / 'metadata' / 'population_reference_2025.json'
    if population_context is None and mapping_path.exists() and reference_path.exists():
        reference = json.loads(reference_path.read_text(encoding='utf-8'))
        audited = rebuild_population_context(pd.read_csv(mapping_path, low_memory=False), lga_population,
                    code_aliases=reference.get('lga_code_aliases', {}),
                    independent_national_population=reference['national_population_2025_erp'])
    else:
        audited = context.copy() if audit_fields.issubset(context.columns) else audit_population_context(context, lga_population)
    out = merge_audited_population(frame, audited)
    # Class composition uses Census 2021 residents, independently of ERP 2025.
    remoteness = ensure_remoteness_context().set_index('ndis_service_area')
    for column in remoteness:
        out[column] = out.ndis_service_area.map(remoteness[column])
    out['remoteness_category'] = out.remoteness_category.fillna('Not classified')
    out['remoteness_benchmark_status'] = out.remoteness_benchmark_status.fillna('unavailable_no_classification')
    out.loc[out.ndis_service_area.eq('Australia'), 'remoteness_category'] = 'National'
    out.loc[out.ndis_service_area.eq('Australia'), 'remoteness_benchmark_status'] = 'not_applicable_national'
    districts = pd.read_csv(mapping_path, dtype=str)[['RsdsInSrvcDstrctNm', 'RsdsInStateCd']].drop_duplicates()
    if districts.RsdsInSrvcDstrctNm.duplicated().any():
        raise ValueError('Official district mapping has ambiguous area/state assignments')
    states = out.ndis_service_area.map(districts.set_index('RsdsInSrvcDstrctNm').RsdsInStateCd)
    changed = states.notna() & out.state_acronym.ne(states)
    corrections = out.loc[changed, ['quarter', 'ndis_service_area', 'state_acronym']].copy()
    corrections['verified_state_acronym'] = states.loc[changed]
    if len(corrections):
        audit_path = PROJECT_ROOT / 'data/audits/service_area_state_corrections.csv'
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        corrections.to_csv(audit_path, index=False)
    out['state_acronym'] = states.fillna(out.state_acronym)
    return out

def _weighted_mean(values: pd.Series, weights: pd.Series) -> float:
    values = _numeric(values)
    weights = _numeric(weights)
    mask = values.notna() & weights.notna() & weights.gt(0)
    if not mask.any():
        return np.nan
    return float(np.average(values.loc[mask], weights=weights.loc[mask]))


def _add_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    for column in [
        "population_2025_erp",
        "funded_plans_count",
        "mean_plan_funding",
        "mean_plan_utilisation",
        "service_area_payment_amount",
        "active_provider_count_quarter",
    ]:
        out[column] = _numeric(out[column])

    population = out["population_2025_erp"].where(out["population_2025_erp"].gt(0))
    plans = out["funded_plans_count"].where(out["funded_plans_count"].gt(0))
    providers = out["active_provider_count_quarter"].where(out["active_provider_count_quarter"].gt(0))
    out["funded_plans_per_1000"] = out["funded_plans_count"] / population * 1000
    out["payment_amount_per_funded_plan"] = out["service_area_payment_amount"] / plans
    out["funded_plans_per_active_provider_quarter"] = out["funded_plans_count"] / providers

    if 'remoteness_benchmark_status' not in out:
        out['remoteness_benchmark_status'] = 'unavailable_no_classification'

    national = out.loc[out["ndis_service_area"].eq("Australia")].copy()
    national = national[[
        "quarter",
        "funded_plans_per_1000",
        "mean_plan_utilisation",
        "mean_plan_funding",
        "payment_amount_per_funded_plan",
    ]].rename(columns={
        "funded_plans_per_1000": "benchmark_national_funded_plans_per_1000",
        "mean_plan_utilisation": "benchmark_national_mean_plan_utilisation",
        "mean_plan_funding": "benchmark_national_mean_plan_funding",
        "payment_amount_per_funded_plan": "benchmark_national_payment_amount_per_funded_plan",
    })
    out = out.merge(national, on="quarter", how="left", validate="many_to_one")

    area_rows = out.loc[
        out["geography_level"].eq("NDIS service area")
        & out["remoteness_benchmark_status"].str.startswith('validated', na=False)
    ].copy()
    remoteness_rows: list[dict[str, object]] = []
    for (quarter, remoteness), group in area_rows.groupby(["quarter", "remoteness_category"], dropna=False):
        def peer_mean(metric):
            values = pd.to_numeric(group[metric], errors='coerce').dropna()
            return values.mean() if len(values) >= 2 else np.nan
        remoteness_rows.append({
            "quarter": quarter,
            "remoteness_category": remoteness,
            "benchmark_remoteness_funded_plans_per_1000": peer_mean('funded_plans_per_1000'),
            "benchmark_remoteness_mean_plan_utilisation": peer_mean('mean_plan_utilisation'),
            "benchmark_remoteness_mean_plan_funding": peer_mean('mean_plan_funding'),
            "benchmark_remoteness_payment_amount_per_funded_plan": peer_mean('payment_amount_per_funded_plan'),
        })
    remoteness_columns = [
        "quarter",
        "remoteness_category",
        "benchmark_remoteness_funded_plans_per_1000",
        "benchmark_remoteness_mean_plan_utilisation",
        "benchmark_remoteness_mean_plan_funding",
        "benchmark_remoteness_payment_amount_per_funded_plan",
    ]
    remoteness_frame = pd.DataFrame(remoteness_rows, columns=remoteness_columns)
    out = out.merge(remoteness_frame, on=["quarter", "remoteness_category"], how="left", validate="many_to_one")

    service_totals = (
        out.loc[out["geography_level"].eq("NDIS service area")]
        .groupby("quarter", as_index=False)
        .agg(
            allocated_service_area_funded_plans=("funded_plans_count", lambda values: values.sum(min_count=1)),
            allocated_service_area_payment_amount=("service_area_payment_amount", lambda values: values.sum(min_count=1)),
        )
    )
    national_totals = out.loc[out["geography_level"].eq("National"), [
        "quarter", "funded_plans_count", "service_area_payment_amount"
    ]].rename(columns={
        "funded_plans_count": "national_funded_plans_count",
        "service_area_payment_amount": "national_payment_amount",
    })
    reconciliation = national_totals.merge(service_totals, on="quarter", how="outer", validate="one_to_one")
    reconciliation["unallocated_funded_plans_count"] = (
        reconciliation["national_funded_plans_count"] - reconciliation["allocated_service_area_funded_plans"]
    )
    reconciliation["funded_plan_allocation_coverage"] = (
        reconciliation["allocated_service_area_funded_plans"] / reconciliation["national_funded_plans_count"]
    )
    reconciliation["unallocated_or_suppressed_payment_amount"] = (
        reconciliation["national_payment_amount"] - reconciliation["allocated_service_area_payment_amount"]
    )
    reconciliation["payment_allocation_coverage"] = (
        reconciliation["allocated_service_area_payment_amount"] / reconciliation["national_payment_amount"]
    )
    out = out.merge(reconciliation, on="quarter", how="left", validate="many_to_one")

    gap_pairs = [
        ("funded_plans_per_1000", "funded_plans_per_1000"),
        ("mean_plan_utilisation", "mean_plan_utilisation"),
        ("mean_plan_funding", "mean_plan_funding"),
        ("payment_amount_per_funded_plan", "payment_amount_per_funded_plan"),
    ]
    for observed, stem in gap_pairs:
        out[f"{stem}_gap_from_national"] = out[f"benchmark_national_{stem}"] - out[observed]
        out[f"{stem}_gap_from_remoteness"] = out[f"benchmark_remoteness_{stem}"] - out[observed]

    baseline = out.loc[out["quarter"].eq(BASELINE_QUARTER), [
        "ndis_service_area",
        "funded_plans_per_1000",
        "mean_plan_utilisation",
        "mean_plan_funding",
        "payment_amount_per_funded_plan",
    ]].drop_duplicates("ndis_service_area")
    baseline = baseline.rename(columns={
        "funded_plans_per_1000": "baseline_funded_plans_per_1000",
        "mean_plan_utilisation": "baseline_mean_plan_utilisation",
        "mean_plan_funding": "baseline_mean_plan_funding",
        "payment_amount_per_funded_plan": "baseline_payment_amount_per_funded_plan",
    })
    out = out.merge(baseline, on="ndis_service_area", how="left", validate="many_to_one")
    out["baseline_quarter"] = BASELINE_QUARTER
    for metric in ("funded_plans_per_1000", "mean_plan_utilisation", "mean_plan_funding", "payment_amount_per_funded_plan"):
        out[f"{metric}_change_from_baseline"] = out[metric] - out[f"baseline_{metric}"]

    out["population_reference_year"] = 2025
    out["is_latest_release"] = out["quarter_end_date"].eq(out["quarter_end_date"].max())

    def quality_flags(row: pd.Series) -> str:
        flags: list[str] = []
        if pd.isna(row["funded_plans_count"]):
            flags.append("funded_plans_count_unavailable")
        if pd.isna(row["service_area_payment_amount"]):
            flags.append("payment_amount_unavailable")
        if pd.isna(row["active_provider_count_quarter"]):
            flags.append("provider_count_unavailable")
        if pd.isna(row["population_2025_erp"]) or row["population_2025_erp"] <= 0:
            flags.append("population_denominator_unavailable")
        if row.get("remoteness_category") == "Not validated":
            flags.append("remoteness_peer_benchmark_unavailable")
        if row.get("payment_data_status") == "lower_bound_suppressed_item_amounts":
            flags.append("payment_total_is_lower_bound")
        return ";".join(flags) if flags else "complete"

    out["data_quality_flag"] = out.apply(quality_flags, axis=1)
    return out


CANONICAL_COLUMNS = [
    "quarter",
    "quarter_end_date",
    "calendar_year",
    "calendar_quarter",
    "financial_year",
    "financial_year_quarter",
    "geography_level",
    "ndis_service_area",
    "state_acronym",
    "remoteness_category",
    "remoteness_basis",
    "remoteness_benchmark_status",
    "population_2025_erp",
    "population_reference_year",
    "population_denominator_status",
    "population_match_coverage",
    "original_population_2025_erp",
    "population_audit_note",
    "funded_plans_count",
    "funded_plans_per_1000",
    "mean_plan_funding",
    "mean_plan_utilisation",
    "service_area_payment_amount",
    "payment_amount_per_funded_plan",
    "payment_item_rows_total",
    "payment_item_rows_reported",
    "payment_item_rows_suppressed",
    "payment_item_row_coverage",
    "payment_data_status",
    "active_provider_count_quarter",
    "funded_plans_per_active_provider_quarter",
    "benchmark_national_funded_plans_per_1000",
    "benchmark_national_mean_plan_utilisation",
    "benchmark_national_mean_plan_funding",
    "benchmark_national_payment_amount_per_funded_plan",
    "benchmark_remoteness_funded_plans_per_1000",
    "benchmark_remoteness_mean_plan_utilisation",
    "benchmark_remoteness_mean_plan_funding",
    "benchmark_remoteness_payment_amount_per_funded_plan",
    "funded_plans_per_1000_gap_from_national",
    "mean_plan_utilisation_gap_from_national",
    "mean_plan_funding_gap_from_national",
    "payment_amount_per_funded_plan_gap_from_national",
    "funded_plans_per_1000_gap_from_remoteness",
    "mean_plan_utilisation_gap_from_remoteness",
    "mean_plan_funding_gap_from_remoteness",
    "payment_amount_per_funded_plan_gap_from_remoteness",
    "baseline_quarter",
    "baseline_funded_plans_per_1000",
    "baseline_mean_plan_utilisation",
    "baseline_mean_plan_funding",
    "baseline_payment_amount_per_funded_plan",
    "funded_plans_per_1000_change_from_baseline",
    "mean_plan_utilisation_change_from_baseline",
    "mean_plan_funding_change_from_baseline",
    "payment_amount_per_funded_plan_change_from_baseline",
    "national_funded_plans_count",
    "allocated_service_area_funded_plans",
    "unallocated_funded_plans_count",
    "funded_plan_allocation_coverage",
    "national_payment_amount",
    "allocated_service_area_payment_amount",
    "unallocated_or_suppressed_payment_amount",
    "payment_allocation_coverage",
    "source_period_end_date",
    "source_release_date",
    "source_status",
    *[metric + '_source_status' for metric in METRIC_SOURCE_FAMILIES],
    "data_quality_flag",
    "is_latest_release",
]


def build_canonical_master(raw_dir: Path = RAW_NDIA_DIR, seed_path: Path = SEED_MASTER,
                           *, from_quarter: str | None = None, include_partial: bool = False,
                           population_context: pd.DataFrame | None = None) -> pd.DataFrame:
    seed = _load_seed_master(seed_path)
    releases = _source_paths(raw_dir, include_partial=include_partial)
    release_frames = []
    for release, paths in sorted(releases.items()):
        rebuilt = _build_release(release, paths)
        if len(paths) < len(SOURCE_FAMILIES) and not seed.empty:
            inherited = seed.loc[seed.quarter.eq(rebuilt.quarter.iloc[0])].set_index('ndis_service_area')
            official = rebuilt.set_index('ndis_service_area')
            rebuilt = official.combine_first(inherited)
            # Retain seed values only for absent families, never replace an
            # official suppression/missing row with a seemingly precise seed.
            for metric, family in METRIC_SOURCE_FAMILIES.items():
                if family in paths:
                    rebuilt[metric] = official[metric].reindex(rebuilt.index)
                    rebuilt[metric + '_source_status'] = official[metric + '_source_status'].reindex(rebuilt.index).fillna('unavailable_official_source_row')
                else:
                    rebuilt[metric + '_source_status'] = np.where(rebuilt[metric].notna(), 'inherited_seed_unverified', 'unavailable_source_family')
            rebuilt = rebuilt.reset_index()
        release_frames.append(rebuilt)
    if release_frames:
        source_quarters = {frame["quarter"].iloc[0] for frame in release_frames}
        seed = seed.loc[~seed["quarter"].isin(source_quarters)].copy()
    combined = pd.concat([seed, *release_frames], ignore_index=True, sort=False)
    from .ndis_historical import historical_supplement_rows,merge_historical_supplements
    valid_areas=set(combined.get('ndis_service_area',pd.Series(dtype=str)).dropna())-{'Australia'}
    historical,historical_audit=historical_supplement_rows(raw_dir,valid_areas)
    combined=merge_historical_supplements(combined,historical)
    if combined.empty:raise RuntimeError('No seed master or complete local NDIA quarterly release was available.')
    combined['quarter_end_date']=pd.to_datetime(combined['quarter_end_date'],errors='raise')
    if historical_audit:
        history_audit_path=PROJECT_ROOT/'data/audits/historical_supplement_validation.json'
        history_audit_path.write_text(json.dumps(historical_audit,indent=2)+'\n',encoding='utf-8')
    if from_quarter is not None:
        start = _quarter_end_date(from_quarter)
        if start is None:
            raise ValueError('from_quarter must be a financial-quarter label such as FY2023-24 Q4')
        combined = combined.loc[combined.quarter_end_date.ge(start)].copy()
    if combined.empty:
        raise RuntimeError("No seed master or complete local NDIA quarterly release was available.")
    combined = _add_context(combined, population_context=population_context)
    combined = _add_metrics(combined)
    combined["_national_order"] = np.where(combined["geography_level"].eq("National"), 0, 1)
    combined = combined.sort_values(["quarter_end_date", "_national_order", "ndis_service_area"]).drop(columns="_national_order")
    combined = combined.drop_duplicates(["quarter", "ndis_service_area"], keep="last")

    for column in [
        "population_2025_erp",
        "funded_plans_count",
        "service_area_payment_amount",
        "active_provider_count_quarter",
        "payment_item_rows_total",
        "payment_item_rows_reported",
        "payment_item_rows_suppressed",
    ]:
        combined[column] = _numeric(combined[column]).round().astype("Int64")
    combined["mean_plan_funding"] = _numeric(combined["mean_plan_funding"]).round().astype("Int64")
    combined["mean_plan_utilisation"] = _numeric(combined["mean_plan_utilisation"]).round(1)
    metric_columns = [column for column in CANONICAL_COLUMNS if column not in {
        "quarter", "quarter_end_date", "financial_year", "geography_level", "ndis_service_area", "state_acronym",
        "remoteness_category", "remoteness_basis", "remoteness_benchmark_status", "population_denominator_status",
        "payment_data_status", "baseline_quarter", "source_period_end_date", "source_release_date", "source_status",
        "data_quality_flag", "is_latest_release", "population_audit_note",
        *[metric + '_source_status' for metric in METRIC_SOURCE_FAMILIES],
        "calendar_year", "calendar_quarter", "financial_year_quarter", "population_reference_year",
        "population_2025_erp", "funded_plans_count", "mean_plan_funding", "mean_plan_utilisation",
        "service_area_payment_amount", "active_provider_count_quarter",
    }]
    combined[metric_columns] = combined[metric_columns].apply(pd.to_numeric, errors="coerce").round(6)
    context_columns = [column for column in combined if column.startswith('remoteness_') and column not in CANONICAL_COLUMNS]
    return combined[CANONICAL_COLUMNS + context_columns].reset_index(drop=True)


def validate_canonical_master(canonical: pd.DataFrame) -> None:
    """Fail before publication when the dashboard contract is incomplete."""
    missing_columns = [column for column in CANONICAL_COLUMNS if column not in canonical.columns]
    if missing_columns:
        raise ValueError("Canonical master is missing columns: " + ", ".join(missing_columns))
    if canonical.empty:
        raise ValueError("Canonical master contains no rows.")
    if canonical.duplicated(["quarter", "ndis_service_area"]).any():
        raise ValueError("Canonical master contains duplicate quarter–service area keys.")

    quarter_dates = pd.to_datetime(canonical["quarter_end_date"], errors="coerce")
    if quarter_dates.isna().any():
        raise ValueError("Canonical master contains invalid quarter_end_date values.")
    latest_date = quarter_dates.max()
    latest = canonical.loc[quarter_dates.eq(latest_date)]
    service_rows = latest.loc[latest["geography_level"].eq("NDIS service area")]
    national_rows = latest.loc[latest["geography_level"].eq("National")]
    if len(service_rows) != 80:
        raise ValueError(f"Latest quarter contains {len(service_rows)} service-area rows; expected 80.")
    if len(national_rows) != 1:
        raise ValueError(f"Latest quarter contains {len(national_rows)} national rows; expected 1.")
    if service_rows["funded_plans_count"].isna().any():
        raise ValueError("Latest quarter contains missing service-area funded-plan counts.")
    populations = pd.to_numeric(canonical.population_2025_erp, errors='coerce')
    status = canonical.population_denominator_status.astype('string')
    quarantined = status.str.startswith(('quarantined_', 'unavailable'), na=False)
    flagged = canonical.data_quality_flag.astype('string').str.contains('population_denominator_unavailable', na=False)
    if (populations.notna() & (~np.isfinite(populations) | populations.le(0))).any() or (populations.isna() & ~(quarantined & flagged)).any():
        raise ValueError('Missing population denominators must be explicitly quarantined and flagged; non-positive values are invalid.')
    if (quarantined & populations.notna()).any():
        raise ValueError('Quarantined population denominators must be missing, not retained numeric values.')
    expected_rates = pd.to_numeric(canonical.funded_plans_count, errors='coerce') / populations * 1000
    observed_rates = pd.to_numeric(canonical.funded_plans_per_1000, errors='coerce')
    comparable = populations.notna() & canonical.funded_plans_count.notna()
    if not np.isclose(observed_rates.loc[comparable].astype(float), expected_rates.loc[comparable].astype(float), atol=1e-6, rtol=1e-8).all():
        raise ValueError('Population rates are missing or do not match the validated denominator.')
    rate_columns = ['funded_plans_per_1000', 'funded_plans_per_1000_gap_from_national',
                    'funded_plans_per_1000_gap_from_remoteness', 'baseline_funded_plans_per_1000',
                    'funded_plans_per_1000_change_from_baseline']
    if canonical.loc[populations.isna(), rate_columns].notna().any().any():
        raise ValueError('Population-dependent rates, gaps and baselines must be missing for quarantined denominators.')
    if service_rows[["mean_plan_funding", "mean_plan_utilisation", "service_area_payment_amount"]].isna().any().any():
        raise ValueError("Latest quarter contains missing displayed service-area funding, utilisation or payment measures.")
    claimed_valid_remoteness = service_rows["remoteness_category"].ne("Not validated")
    if claimed_valid_remoteness.any() and service_rows.loc[
        claimed_valid_remoteness, "remoteness_benchmark_status"
    ].ne("validated_population_weighted_remoteness").any():
        raise ValueError("Unvalidated remoteness categories cannot be published as peer benchmarks.")
    national = national_rows.iloc[0]
    for coverage_column in ("funded_plan_allocation_coverage", "payment_allocation_coverage"):
        coverage = pd.to_numeric(pd.Series([national[coverage_column]]), errors="coerce").iloc[0]
        if pd.isna(coverage) or coverage <= 0 or coverage > 1.001:
            raise ValueError(f"Latest-quarter {coverage_column} is missing or outside the valid reconciliation range.")
    if not latest["is_latest_release"].fillna(False).astype(bool).all():
        raise ValueError("Latest-quarter rows are not consistently marked as the latest release.")


def _compatibility_rows(canonical: pd.DataFrame, seed: pd.DataFrame) -> pd.DataFrame:
    # Refresh overlapping snapshots too: revised denominators and backfilled
    # source releases must reach existing compatibility outputs.
    new = canonical.copy()
    if new.empty:
        return pd.DataFrame(columns=seed.columns)

    rows = pd.DataFrame(index=new.index)
    if not seed.empty:
        retained=seed.copy()
        retained['ndis_service_area']=retained.ndis_service_area.replace({'ALL':'Australia'})
        retained=retained.drop_duplicates(['quarter','ndis_service_area'],keep='last').set_index(['quarter','ndis_service_area'])
        keys=pd.MultiIndex.from_frame(new[['quarter','ndis_service_area']])
        rows=pd.DataFrame(retained.reindex(keys).to_numpy(),index=new.index,columns=retained.columns)
    rows["reporting_quarter"] = new["quarter"]
    rows["quarter"] = new["quarter"]
    rows["map_key"] = new["ndis_service_area"].replace({"Australia": "ALL"})
    rows["ndis_service_area"] = rows["map_key"]
    rows["state_acronym"] = new["state_acronym"].replace({"AU": "National"})
    rows["service_area_state_label"] = rows["ndis_service_area"] + " (" + rows["state_acronym"] + ")"
    rows["remoteness_category"] = new["remoteness_category"]
    rows["population_2025_erp"] = new["population_2025_erp"]
    rows["funded_plans_count"] = new["funded_plans_count"]
    rows["funded_plans_per_1000_population_2025_erp"] = new["funded_plans_per_1000"]
    rows["service_area_funded_plans_per_1000_population_2025_erp"] = new["funded_plans_per_1000"]
    rows["funded_plans_per_1000"] = new["funded_plans_per_1000"]
    rows["mean_plan_funding"] = new["mean_plan_funding"]
    rows["service_area_mean_plan_funding"] = new["mean_plan_funding"]
    rows["mean_plan_utilisation"] = new["mean_plan_utilisation"]
    rows["service_area_mean_plan_utilisation"] = new["mean_plan_utilisation"]
    rows["service_area_payment_amount"] = new["service_area_payment_amount"]
    rows["payment_amount_per_funded_plan"] = new["payment_amount_per_funded_plan"]
    rows["active_provider_count_quarter"] = new["active_provider_count_quarter"]
    if "active_provider_count_ever" not in rows:
        rows["active_provider_count_ever"] = pd.NA
    rows["funded_plans_per_active_provider_quarter"] = new["funded_plans_per_active_provider_quarter"]

    for scope in ("national", "remoteness"):
        for metric in ("funded_plans_per_1000", "mean_plan_utilisation", "mean_plan_funding", "payment_amount_per_funded_plan"):
            rows[f"benchmark_{scope}_{metric}"] = new[f"benchmark_{scope}_{metric}"]
            rows[f"{metric}_gap_from_{scope}"] = new[f"{metric}_gap_from_{scope}"]

    rows["baseline_funded_plans_per_1000_population_2025_erp"] = new["baseline_funded_plans_per_1000"]
    rows["baseline_mean_plan_utilisation"] = new["baseline_mean_plan_utilisation"]
    rows["baseline_mean_plan_funding"] = new["baseline_mean_plan_funding"]
    rows["baseline_quarter"] = new["baseline_quarter"]
    rows["plans_per_1000_change_from_baseline"] = new["funded_plans_per_1000_change_from_baseline"]
    rows["mean_plan_utilisation_change_from_baseline"] = new["mean_plan_utilisation_change_from_baseline"]
    rows["mean_plan_funding_change_from_baseline"] = new["mean_plan_funding_change_from_baseline"]
    rows["sdac_national_disability_rate_2022"] = 0.214
    rows["sdac_national_disability_per_1000_2022"] = 214.0
    rows["funded_plans_per_1000_population_minus_sdac_national_per_1000"] = new["funded_plans_per_1000"] - 214.0
    rows["funded_plans_per_1000_gap_from_disability_estimate"] = 214.0 - new["funded_plans_per_1000"]
    rows["funded_plans_per_1000_gap_from_historical_baseline"] = new["baseline_funded_plans_per_1000"] - new["funded_plans_per_1000"]
    rows["mean_plan_utilisation_gap_from_historical_baseline"] = new["baseline_mean_plan_utilisation"] - new["mean_plan_utilisation"]
    rows["plans_per_1000_benchmark_value"] = new["benchmark_national_funded_plans_per_1000"]
    rows["mean_utilisation_benchmark_value"] = new["benchmark_national_mean_plan_utilisation"]
    rows["benchmark_basis_label"] = "national mean"
    rows["benchmark_basis_selected"] = "National mean"
    rows["benchmark_reference_quarter"] = BASELINE_QUARTER
    above = new["funded_plans_per_1000_gap_from_national"].lt(0).fillna(False)
    rows["benchmark_position"] = np.where(above, "Above national mean", "Below national mean")
    coverage_low = new["funded_plans_per_1000_gap_from_national"].gt(0).fillna(False)
    utilisation_low = new["mean_plan_utilisation_gap_from_national"].gt(0).fillna(False)
    rows["market_position_typology"] = np.select(
        [coverage_low & utilisation_low, coverage_low & ~utilisation_low, ~coverage_low & utilisation_low],
        ["Lower coverage / lower utilisation", "Lower coverage / higher utilisation", "Higher coverage / lower utilisation"],
        default="Higher coverage / higher utilisation",
    )
    return rows.reindex(columns=seed.columns)


def write_outputs(canonical: pd.DataFrame, *, update_compatibility: bool = True) -> None:
    validate_canonical_master(canonical)
    CANONICAL_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=CANONICAL_OUTPUT.parent,
        prefix=f".{CANONICAL_OUTPUT.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        temporary_output = Path(handle.name)
    try:
        canonical.to_csv(temporary_output, index=False, lineterminator="\n")
        temporary_output.replace(CANONICAL_OUTPUT)
    finally:
        temporary_output.unlink(missing_ok=True)

    if update_compatibility and SEED_MASTER.exists():
        seed = pd.read_csv(SEED_MASTER, low_memory=False)
        additions = _compatibility_rows(canonical, seed)
        compatible = pd.concat([seed, additions], ignore_index=True, sort=False)
        compatible = compatible.drop_duplicates(["quarter", "ndis_service_area"], keep="last")
        compatible["_quarter_end_date"] = compatible["quarter"].map(_quarter_end_date)
        compatible = compatible.sort_values(["_quarter_end_date", "ndis_service_area"]).drop(columns="_quarter_end_date")
        for path in COMPATIBILITY_OUTPUTS:
            compatible.to_csv(path, index=False, lineterminator="\n")


def update_master(*, download: bool = True, raw_dir: Path = RAW_NDIA_DIR,
                  backfill: bool = False, from_quarter: str | None = None,
                  include_partial: bool = False, max_releases: int = 40,
                  population_context: Path | None = None) -> pd.DataFrame:
    if download:
        if backfill or from_quarter is not None:
            releases = download_historical_sources(raw_dir, from_quarter=from_quarter or BASELINE_QUARTER,
                                                   include_partial=include_partial, max_releases=max_releases)
            print(f'Downloaded/verified {len(releases)} official historical releases from {releases[0]} to {releases[-1]}')
        else:
            release = download_latest_sources(raw_dir)
            print(f"Latest complete NDIA release: {release.isoformat()}")
        try:
            from .update_supply_evidence import refresh_competition
            refresh_competition()
        except Exception as exc:
            print(f"Competition refresh unavailable; retaining prior evidence with its original period: {exc}")
    canonical = build_canonical_master(raw_dir=raw_dir, from_quarter=from_quarter or (BASELINE_QUARTER if backfill else None),
                                        include_partial=include_partial,
                                        population_context=pd.read_csv(population_context, low_memory=False) if population_context else None)
    write_outputs(canonical)
    from .build_support_panel import publish_support_panel
    publish_support_panel(canonical=canonical,raw_dir=raw_dir)
    from .update_supply_evidence import publish_support_context
    publish_support_context(raw_dir=raw_dir)
    latest = canonical.loc[canonical["is_latest_release"]]
    print(f"Wrote {len(canonical):,} rows to {CANONICAL_OUTPUT}")
    print(f"Latest quarter: {latest['quarter'].iloc[0]} ({len(latest):,} rows)")
    return canonical


def main() -> None:
    parser = argparse.ArgumentParser(description="Download official NDIA quarterly data and rebuild the master service-area CSV.")
    parser.add_argument("--no-download", action="store_true", help="Use complete releases already stored under data/raw/ndia.")
    parser.add_argument("--raw-dir", type=Path, default=RAW_NDIA_DIR, help="Directory containing normalised quarterly source CSVs.")
    parser.add_argument('--backfill', action='store_true', help=f'Download every complete official release from {BASELINE_QUARTER}, then rebuild retained history.')
    parser.add_argument('--from-quarter', help='Bound download/rebuild history, e.g. "FY2023-24 Q4"; implies historical download.')
    parser.add_argument('--include-partial', action='store_true', help='Include retained partial source families with explicit per-metric lineage; latest-quarter validation still applies.')
    parser.add_argument('--max-releases', type=int, default=40, help='Hard maximum number of releases in one historical download (default 40).')
    parser.add_argument('--population-context', type=Path, help='Audited/rebuilt population context CSV; preserves independent national source and coverage flags.')
    args = parser.parse_args()
    update_master(download=not args.no_download, raw_dir=args.raw_dir, backfill=args.backfill,
                  from_quarter=args.from_quarter, include_partial=args.include_partial,
                  max_releases=args.max_releases, population_context=args.population_context)


if __name__ == "__main__":
    main()
