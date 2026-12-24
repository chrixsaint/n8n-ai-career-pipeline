import asyncio
import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(
    title="PhD Collector",
    version="0.5.0",
)


EURAXESS_SEARCH_URL = "https://euraxess.ec.europa.eu/jobs/search"
EURAXESS_JOB_URL = "https://euraxess.ec.europa.eu/jobs"

SEARCH_PROFILES_PATH = Path("/app/config/search_profiles.json")


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Small delay between EURAXESS requests.
# This helps avoid triggering 429 Too Many Requests.
REQUEST_DELAY_SECONDS = 1.0

# Retry configuration for temporary EURAXESS throttling.
MAX_RETRIES = 3

# Retry delays:
# attempt 1 -> 2 sec
# attempt 2 -> 4 sec
# attempt 3 -> 8 sec
RETRY_BACKOFF_SECONDS = 2.0

MAX_EXTERNAL_LINKS_PER_OFFER = 2
MAX_READABLE_TEXT_CHARS = 16000
EXTERNAL_FETCH_SEMAPHORE = asyncio.Semaphore(4)
EXTERNAL_PAGE_CACHE = {}
DOCUMENT_TYPES = [
    "academic_cv",
    "motivation_letter",
    "research_statement",
    "phd_research_proposal",
    "transcripts",
    "degree_certificates",
    "proof_of_english",
    "referee_contacts",
    "recommendation_letters",
    "thesis_or_dissertation_summary",
    "passport_or_id",
    "mobility_declaration",
    "application_form",
]


# ---------------------------------------------------------------------------
# Load search profiles
# ---------------------------------------------------------------------------


def load_search_profiles() -> list[dict]:
    with SEARCH_PROFILES_PATH.open(encoding="utf-8") as profile_file:
        return json.load(profile_file)["profiles"]


# ---------------------------------------------------------------------------
# Request model
# ---------------------------------------------------------------------------


class SearchRequest(BaseModel):
    countries: list[str] = Field(default_factory=list)
    research_fields: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    max_results: int = Field(default=50, ge=1, le=100)


# ---------------------------------------------------------------------------
# EURAXESS filter mappings
# ---------------------------------------------------------------------------

RESEARCH_FIELD_IDS = {
    "biochemistry": "50",
    "biological engineering": "40",
    "biological sciences": "38",
    "biology": "41",
    "biomaterial engineering": "167",
    "biomedical engineering": "168",
    "biophysics": "348",
    "biotechnology": "402",
    "chemical engineering": "169",
    "chemistry": "47",
    "computational chemistry": "52",
    "computational mathematics": "304",
    "computer science": "78",
    "health sciences": "6037",
    "instrumental analysis": "56",
    "laboratory technology": "420",
}


COUNTRY_IDS = {
    "austria": "791",
    "belgium": "792",
    "denmark": "757",
    "finland": "760",
    "france": "793",
    "germany": "794",
    "hungary": "748",
    "ireland": "763",
    "italy": "781",
    "netherlands": "798",
    "norway": "768",
    "romania": "751",
    "spain": "788",
    "sweden": "770",
    "switzerland": "799",
}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def get_client_headers() -> dict:
    return {
        "User-Agent": (
            "Mozilla/5.0 "
            "(X11; Linux x86_64) "
            "AppleWebKit/537.36 "
            "(KHTML, like Gecko) "
            "Chrome/140 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
        "Connection": "keep-alive",
    }


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    **kwargs,
) -> httpx.Response:
    """
    Make an HTTP request with conservative retry handling.

    EURAXESS can temporarily respond with HTTP 429 when too many
    requests arrive in a short period.
    """

    last_response = None

    for attempt in range(MAX_RETRIES + 1):
        if attempt > 0:
            delay = RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1))
            time.sleep(delay)

        response = client.request(
            method,
            url,
            **kwargs,
        )

        last_response = response

        if response.status_code != 429:
            response.raise_for_status()
            return response

        # If EURAXESS gives Retry-After, respect it when possible.
        retry_after = response.headers.get("Retry-After")

        if retry_after:
            try:
                retry_seconds = float(retry_after)
                time.sleep(min(retry_seconds, 30.0))
            except ValueError:
                pass

    if last_response is not None:
        last_response.raise_for_status()

    raise RuntimeError("EURAXESS request failed after retries")


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def extract_job_urls(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")

    urls = set()

    for link in soup.find_all("a", href=True):
        href = urlparse(urljoin(EURAXESS_SEARCH_URL, link["href"])).path

        match = re.fullmatch(r"/jobs/(\d+)", href)

        if match:
            urls.add(f"https://euraxess.ec.europa.eu{href}")

    return sorted(urls)


def _form_payload(
    form,
    extra: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    payload = []

    for control in form.find_all("input"):
        name = control.get("name")

        if name and control.get("type", "text") not in {"submit", "button", "file"}:
            payload.append(
                (
                    name,
                    control.get("value", ""),
                )
            )

    payload.extend(extra)

    return payload


def _selected_option(
    form,
    name: str,
    default: str = "",
) -> str:
    select = form.find(
        "select",
        attrs={"name": name},
    )

    if not select:
        return default

    option = select.find("option", selected=True) or select.find("option")

    return option.get("value", default) if option else default


def _filter_ids(
    values: list[str],
    mapping: dict[str, str],
    label: str,
) -> list[str]:
    result = []
    unknown = []

    for value in values:
        key = value.strip().casefold()

        if key in mapping:
            result.append(mapping[key])

        elif value.strip().isdigit() and value.strip() in mapping.values():
            result.append(value.strip())

        else:
            unknown.append(value)

    if unknown:
        raise HTTPException(
            status_code=400,
            detail=(f"Unknown {label}: {', '.join(unknown)}"),
        )

    return list(dict.fromkeys(result))


def _next_page_url(
    html: str,
    current_url: str,
) -> str:
    soup = BeautifulSoup(html, "html.parser")

    current_page = int(parse_qs(urlparse(current_url).query).get("page", ["0"])[0])

    candidates = []

    for link in soup.find_all("a", href=True):
        href = urljoin(
            current_url,
            link["href"],
        )

        page_values = parse_qs(urlparse(href).query).get("page", [])

        if (
            page_values
            and page_values[0].isdigit()
            and int(page_values[0]) > current_page
        ):
            candidates.append(
                (
                    int(page_values[0]),
                    href,
                )
            )

    return min(candidates)[1] if candidates else ""


# ---------------------------------------------------------------------------
# EURAXESS search
# ---------------------------------------------------------------------------


def _search_euraxess(
    client: httpx.Client,
    keyword: str,
    country_ids: list[str],
    research_field_ids: list[str],
    max_results: int,
) -> tuple[list[str], int, bool]:

    # ---------------------------------------------------------
    # Initial EURAXESS page
    # ---------------------------------------------------------

    time.sleep(REQUEST_DELAY_SECONDS)

    initial = _request_with_retry(
        client,
        "GET",
        EURAXESS_SEARCH_URL,
    )

    soup = BeautifulSoup(
        initial.text,
        "html.parser",
    )

    facet_form = soup.find(
        "form",
        id="oe-list-pages-facets-form",
    )

    keyword_form = soup.find(
        "form",
        id="rtd-euraxess-portal-oe-list-page-search",
    )

    if not facet_form or not keyword_form:
        raise RuntimeError("EURAXESS search forms were not found")

    # ---------------------------------------------------------
    # Keyword search
    # ---------------------------------------------------------

    keyword_entity = _selected_option(
        keyword_form,
        "search_entity",
        "13934",
    )

    if keyword:
        payload = [
            item
            for item in _form_payload(
                keyword_form,
                [],
            )
            if item[0]
            not in {
                "keywords",
                "search_entity",
            }
        ]

        payload.extend(
            [
                ("keywords", keyword),
                (
                    "search_entity",
                    keyword_entity,
                ),
            ]
        )

        time.sleep(REQUEST_DELAY_SECONDS)

        response = _request_with_retry(
            client,
            "POST",
            EURAXESS_SEARCH_URL,
            data=httpx.QueryParams(payload),
        )

        # Refresh facet form after keyword search.
        filtered_soup = BeautifulSoup(
            response.text,
            "html.parser",
        )

        facet_form = (
            filtered_soup.find(
                "form",
                id="oe-list-pages-facets-form",
            )
            or facet_form
        )

    # ---------------------------------------------------------
    # Apply facet filters
    # ---------------------------------------------------------

    payload = _form_payload(
        facet_form,
        [
            (
                "positions[]",
                "php_positions",
            ),
            *[
                (
                    "job_country[]",
                    value,
                )
                for value in country_ids
            ],
            *[
                (
                    "job_research_field[]",
                    value,
                )
                for value in research_field_ids
            ],
        ],
    )

    time.sleep(REQUEST_DELAY_SECONDS)

    response = _request_with_retry(
        client,
        "POST",
        EURAXESS_SEARCH_URL,
        data=httpx.QueryParams(payload),
    )

    urls = set(extract_job_urls(response.text))

    pages_fetched = 1

    current_url = str(response.url)

    seen_pages = {current_url}

    # ---------------------------------------------------------
    # Pagination
    # ---------------------------------------------------------

    while len(urls) < max_results:
        next_url = _next_page_url(
            response.text,
            current_url,
        )

        if not next_url or next_url in seen_pages:
            break

        seen_pages.add(next_url)

        time.sleep(REQUEST_DELAY_SECONDS)

        response = _request_with_retry(
            client,
            "GET",
            next_url,
        )

        new_urls = set(extract_job_urls(response.text))

        before = len(urls)

        urls.update(new_urls)

        pages_fetched += 1

        current_url = str(response.url)

        if len(urls) == before:
            break

    return (
        sorted(urls)[:max_results],
        pages_fetched,
        bool(keyword or country_ids or research_field_ids),
    )


# ---------------------------------------------------------------------------
# HTML extraction
# ---------------------------------------------------------------------------


def extract_sections(html: str) -> dict:
    soup = BeautifulSoup(
        html,
        "html.parser",
    )

    sections = {}

    for heading in soup.find_all(["h2", "h3"]):
        title = heading.get_text(
            " ",
            strip=True,
        )

        if not title:
            continue

        content = []

        for sibling in heading.find_next_siblings():
            if sibling.name in [
                "h2",
                "h3",
            ]:
                break

            text = sibling.get_text(
                " ",
                strip=True,
            )

            if text:
                content.append(text)

        if content:
            sections[title] = " ".join(content)

    return sections


def clean_text(
    value: str | None,
) -> str:
    if not value:
        return ""

    return re.sub(
        r"\s+",
        " ",
        value,
    ).strip()


def extract_title(
    html: str,
) -> str:

    if not html:
        return ""

    soup = BeautifulSoup(
        html,
        "html.parser",
    )

    title_element = soup.select_one("h1.ecl-content-block__title, h1.job-title")

    if title_element:
        title = clean_text(
            title_element.get_text(
                " ",
                strip=True,
            )
        )

        if title:
            return title.rstrip(".").strip()

    for selector in [
        "meta[property='og:title']",
        "meta[name='twitter:title']",
    ]:
        element = soup.select_one(selector)

        value = element.get("content", "") if element else ""

        value = clean_text(value)

        if value:
            return (
                re.split(
                    r"\s+\|\s+EURAXESS\b",
                    value,
                    maxsplit=1,
                )[0]
                .rstrip(".")
                .strip()
            )

    page_title = soup.find("title")

    if page_title:
        value = clean_text(
            page_title.get_text(
                " ",
                strip=True,
            )
        )

        return (
            re.split(
                r"\s+\|\s+EURAXESS\b",
                value,
                maxsplit=1,
            )[0]
            .rstrip(".")
            .strip()
        )

    return ""


def first_match(
    pattern: str,
    text: str,
) -> str:

    match = re.search(
        pattern,
        text,
        re.IGNORECASE | re.DOTALL,
    )

    if not match:
        return ""

    return clean_text(match.group(1))


def extract_research_fields(
    job_information_text: str,
) -> list[str]:

    if not job_information_text:
        return []

    values = []

    field_text = re.sub(
        r"^.*?Research Field\s+",
        "",
        job_information_text,
        flags=re.IGNORECASE,
    )

    field_pattern = re.compile(
        r"(?:^|\s)"
        r"([A-Z][A-Za-z ]+?)"
        r"\s*[»]\s*"
        r"(.*?)(?=\s+[A-Z][A-Za-z ]+?\s*[»]"
        r"|\s+Researcher Profile"
        r"|$)"
    )

    for match in field_pattern.finditer(field_text):
        category = clean_text(match.group(1))

        value = clean_text(match.group(2))

        if value.lower() == "other":
            value = category

        if value and value not in values:
            values.append(value)

    if values:
        return values

    return [
        value
        for value in (
            clean_text(part).strip("» ")
            for part in re.split(
                r"\s+Research Field\s+",
                job_information_text,
            )
        )
        if value
    ]


def extract_numbered_tasks(
    text: str,
) -> list[str]:

    if not text:
        return []

    task_anchor = re.search(
        r"(?:main|research|doctoral)"
        r"\s+tasks?[^.:]{0,80}"
        r"(?:are|include)\s*:?",
        text,
        re.IGNORECASE,
    )

    if task_anchor:
        text = text[task_anchor.end() :]

    marker = re.compile(r"(?<!\d)\(?\d{1,2}[.)]\)?\s+")

    matches = list(marker.finditer(text))

    if not matches:
        return []

    tasks = []

    for index, match in enumerate(matches):
        start = match.end()

        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)

        task = clean_text(text[start:end]).strip(" .;:-")

        if (
            task
            and len(task.split()) <= 80
            and not re.match(
                r"\d{1,2}\s+[A-Z][a-z]{2,9}\s+\d{4}",
                task,
            )
        ):
            if task not in tasks:
                tasks.append(task)

    return tasks


def _section_sentences(
    text: str,
) -> list[str]:
    return [
        clean_text(value)
        for value in re.split(
            r"(?<=[.!?])\s+",
            text,
        )
        if clean_text(value)
    ]


def extract_education_requirements(
    text: str,
) -> list[str]:

    if not text:
        return []

    results = []

    pattern = re.compile(
        r"((?:Master(?:'s)?|Masters|Master)"
        r"\s+degree\s+in\s+[^.;]+)",
        re.IGNORECASE,
    )

    for match in pattern.finditer(text):
        value = clean_text(match.group(1)).rstrip(",")

        value = re.split(
            r"\s+(?:They|The candidate|"
            r"Experience|English)\b",
            value,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]

        degree_match = re.match(
            r"((?:Master(?:'s)?|Masters|Master)"
            r"\s+degree\s+in\s+)(.+)",
            value,
            re.IGNORECASE,
        )

        if not degree_match:
            continue

        prefix, subjects = degree_match.groups()

        subject_groups = re.split(
            r"\s+or\s+",
            subjects,
            flags=re.IGNORECASE,
        )

        subject_values = (
            re.split(
                r"\s*,\s*",
                subject_groups[0],
            )
            + subject_groups[1:]
        )

        for index, subject in enumerate(subject_values):
            subject = clean_text(subject).strip(" .")

            if subject:
                item = clean_text(prefix + subject) if index == 0 else subject

                if item not in results:
                    results.append(item)

    return results


def extract_experience_requirements(
    text: str,
) -> list[str]:

    if not text:
        return []

    results = []

    for sentence in _section_sentences(text):
        match = re.search(
            r"\bexperience\s+"
            r"(?:with|in)\s+"
            r"(.+?)"
            r"(?:\s+or\s+are\s+eager|\.|$)",
            sentence,
            re.IGNORECASE,
        )

        if match:
            value = clean_text(match.group(1)).strip(" .")

            if value and value not in results:
                results.append(value)

    return results


def extract_required_technical_skills(
    text: str,
) -> list[str]:

    skills = []

    patterns = [
        r"physicochemical\s+characterizations?",
        r"in\s+vitro\s+(?:studies|work)",
        r"experimental\s+work",
        r"materials?\s+characterization\s+techniques",
        r"cytotoxicity\s+assays?",
        r"biocompatibility\s+tests?",
    ]

    for pattern in patterns:
        for match in re.finditer(
            pattern,
            text,
            re.IGNORECASE,
        ):
            value = clean_text(match.group(0))

            if value and value.lower() not in {skill.lower() for skill in skills}:
                skills.append(value)

    return skills


def extract_supervisor(
    text: str,
) -> str:

    if not text:
        return ""

    label_pattern = (
        r"Promotor|Co-promotor|Wetsus supervisor|"
        r"Supervisor|Supervisors|Principal investigator|"
        r"Scientific contact"
    )
    name_pattern = re.compile(
        r"(?:Prof\.?\s*(?:Dr\.?)?|Dr\.?)?\s*"
        r"([A-Z][A-Za-z-]+(?:\s+[A-Z]\.?)?"
        r"(?:\s+[A-Z][A-Za-z-]+){1,2})",
        re.IGNORECASE,
    )
    names = []

    label_matches = list(
        re.finditer(
            rf"(?:{label_pattern})\s*:\s*",
            text,
            re.IGNORECASE,
        )
    )

    for index, match in enumerate(label_matches):
        end = (
            label_matches[index + 1].start()
            if index + 1 < len(label_matches)
            else len(text)
        )
        value = clean_text(text[match.end() : end])
        value = re.split(
            r"\s+(?:Project partners|Only applications|Benefits|Selection process)\b",
            value,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        for part in re.split(r"\s*,\s*", value):
            candidate = name_pattern.match(part)
            if not candidate:
                continue
            name = clean_text(candidate.group(1)).rstrip(".,")
            if name.casefold().startswith(("med-uni", "czech", "institute", "uva")):
                continue
            if name.casefold() in {
                "is available",
                "the vacancy will be",
                "for human brain model",
                "details for two referees",
                "nicolas leveille objectives",
            }:
                continue
            if name not in names:
                names.append(name)

    return ", ".join(names)


# ---------------------------------------------------------------------------
# Job information parsing
# ---------------------------------------------------------------------------


def parse_job_information(
    text: str,
) -> dict:

    data = {}

    data["organization"] = first_match(
        r"Organisation/Company\s+(.*?)\s+Department",
        text,
    )

    data["department"] = first_match(
        r"Department\s+(.*?)\s+Research Field",
        text,
    )

    research_raw = first_match(
        r"Research Field\s+(.*?)\s+Researcher Profile",
        text,
    )

    data["research_fields"] = extract_research_fields(research_raw)

    data["researcher_profile"] = first_match(
        r"Researcher Profile\s+(.*?)\s+Positions",
        text,
    )

    profile_match = re.search(
        r"\b(R[1-4])\b",
        data["researcher_profile"],
    )

    if profile_match:
        data["researcher_profile"] = profile_match.group(1)

    data["position_type"] = first_match(
        r"Positions\s+(.*?)\s+Application Deadline",
        text,
    )

    data["application_deadline_raw"] = first_match(
        r"Application Deadline\s+(.*?)\s+Country",
        text,
    )

    data["country"] = first_match(
        r"Country\s+(.*?)\s+Type of Contract",
        text,
    )

    data["contract_type"] = first_match(
        r"Type of Contract\s+(.*?)\s+Job Status",
        text,
    )

    data["employment_status"] = first_match(
        r"Job Status\s+(.*?)\s+Offer Starting Date",
        text,
    )

    data["hours_per_week"] = first_match(
        r"Hours Per Week\s+(.*?)\s+Offer Starting Date",
        text,
    )

    data["start_date_raw"] = first_match(
        r"Offer Starting Date\s+(.*?)\s+Is the job funded",
        text,
    )

    data["funding_framework"] = first_match(
        r"Is the job funded through the EU Research "
        r"Framework Programme\??\s+(.*?)\s+Reference Number",
        text,
    )

    data["reference_number"] = first_match(
        r"Reference Number\s+(.*?)\s+Marie Curie Grant Agreement Number",
        text,
    )

    data["grant_number"] = first_match(
        r"Marie Curie Grant Agreement Number\s+(.*?)"
        r"\s+Is the Job related",
        text,
    )

    data["eu_funding_flag"] = first_match(
        r"Is the job funded through the EU Research Framework "
        r"Programme\??\s+(.*?)\s+(?:Reference Number|Marie Curie Grant Agreement Number|Is the Job related)",
        text,
    )

    data["research_infrastructure"] = first_match(
        r"Is the Job related to staff position within a Research "
        r"Infrastructure\?\s+(.*?)(?:$|\s+Reference Number)",
        text,
    )

    return data


def parse_location(
    text: str,
) -> dict:

    return {
        "city": first_match(
            r"(?:Selected City|City)\s+(.*?)\s+Postal Code",
            text,
        ),
        "state_province": first_match(
            r"State/Province\s+(.*?)\s+(?:Selected City|City|Postal Code)",
            text,
        ),
        "postal_code": first_match(
            r"Postal Code\s+(.*?)\s+Street",
            text,
        ),
        "street": first_match(
            r"Street\s+(.*?)\s+Geofield",
            text,
        ),
        "number_of_positions": first_match(
            r"Number of offers available\s+(\d+)",
            text,
        ),
        "organization": first_match(
            r"Company/Institute\s+(.*?)\s+Country",
            text,
        ),
    }


def parse_contact(
    text: str,
) -> dict:

    return {
        "contact_email": first_match(
            r"E-Mail\s+([^\s]+@[^\s]+)",
            text,
        ),
        "contact_phone": first_match(
            r"Phone\s+([+\d][\d\s/-]+)",
            text,
        ),
        "contact_city": first_match(
            r"City\s+(.*?)\s+(?:Website|Street|Postal Code|E-Mail|Phone|$)",
            text,
        ),
        "contact_state_province": first_match(
            r"State/Province\s+(.*?)\s+City",
            text,
        ),
        "contact_website": first_match(
            r"Website\s+(https?://\S+)",
            text,
        ),
    }


def extract_application_details(text: str) -> dict:
    emails = list(dict.fromkeys(re.findall(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text)))
    urls = list(dict.fromkeys(re.findall(r"https?://\S+", text)))
    return {
        "emails": emails,
        "urls": [url.rstrip(".,)") for url in urls],
        "method": clean_text(text),
    }


def extract_additional_sections(text: str) -> dict:
    def section(label: str, next_labels: str) -> str:
        return first_match(
            rf"{label}\s+(.*?)(?=\s+(?:{next_labels})\b|$)",
            text,
        )

    return {
        "benefits": section(
            "Benefits",
            "Eligibility criteria|Selection process|Additional comments|Website for additional job details",
        ),
        "eligibility_requirements": section(
            "Eligibility criteria",
            "Selection process|Additional comments|Website for additional job details",
        ),
        "selection_process": section(
            "Selection process",
            "Additional comments|Website for additional job details",
        ),
        "additional_comments": section(
            "Additional comments", "Website for additional job details"
        ),
    }


def extract_contract_and_compensation(text: str) -> dict:
    duration = first_match(
        r"(?:contract|position)\s+(?:duration|of)\s*:?\s*([^.;]+)",
        text,
    )
    salary = first_match(
        r"((?:salary|living allowance|stipend|remuneration)[^.;]*(?:EUR|€|USD|PLN|HUF)[^.;]*)",
        text,
    )
    return {
        "contract_duration": duration,
        "salary_details": salary,
    }


def extract_application_forms(text: str) -> list[str]:
    match = re.search(
        r"Internal Application form\(s\) needed\s+(.*?)(?=\s+Download|$)",
        text,
        re.IGNORECASE,
    )
    if not match:
        return []
    return [
        clean_text(value)
        for value in re.split(r"\s+(?=[A-Z][^ ]+\.(?:pdf|docx?))", match.group(1))
        if clean_text(value)
    ]


def external_application_enrichment_enabled() -> bool:
    return os.getenv(
        "ENABLE_EXTERNAL_APPLICATION_ENRICHMENT",
        "false",
    ).strip().casefold() in {"1", "true", "yes", "on"}


def _empty_document_requirement() -> dict:
    return {
        "status": "UNKNOWN",
        "evidence_basis": "NO_EVIDENCE_FOUND",
        "confidence": "LOW",
        "source_url": "",
        "source_section": "",
        "source_excerpt": "",
        "manual_review_required": True,
    }


def _application_enrichment_template() -> dict:
    return {
        "status": "NO_CANDIDATE_URL",
        "attempted_at": datetime.now(UTC).isoformat(),
        "cache_status": "BYPASSED",
        "external_sources": [],
        "application_routes": {
            "methods": [],
            "emails": [],
            "forms": [],
        },
        "document_requirements": {
            document_type: _empty_document_requirement()
            for document_type in DOCUMENT_TYPES
        },
        "enrichment_summary": {
            "document_requirements_verifiable": False,
            "external_portal_dependency": False,
            "manual_review_required": False,
            "manual_review_reasons": [],
        },
    }


def discover_application_links(
    sections: dict,
    normalized: dict,
) -> list[str]:
    candidates = {}
    relevant_sections = [
        ("Where to apply", 8),
        ("Additional Information", 5),
        ("Requirements", 3),
        ("Offer Description", 2),
    ]
    url_pattern = re.compile(r"https?://[^\s<>\"']+")

    for section_name, section_weight in relevant_sections:
        text = sections.get(section_name, "")
        for match in url_pattern.finditer(text):
            candidate = match.group(0).rstrip(".,);…")
            parsed = urlparse(candidate)
            if not parsed.netloc or "euraxess.ec.europa.eu/jobs/" in candidate:
                continue

            context = text[max(0, match.start() - 160) : match.end() + 160].casefold()
            score = section_weight
            score += sum(
                3
                for signal in [
                    "apply",
                    "application",
                    "application portal",
                    "online application",
                    "how to apply",
                    "upload documents",
                    "call for applications",
                    "vacancy",
                    "recruitment",
                ]
                if signal in context
            )

            path_text = f"{parsed.netloc}{parsed.path}".casefold()
            if any(
                signal in path_text
                for signal in [
                    "apply",
                    "application",
                    "portal",
                    "vacanc",
                    "recruit",
                    "call",
                ]
            ):
                score += 4
            if parsed.path in {"", "/"} and not any(
                signal in context
                for signal in [
                    "apply",
                    "application",
                    "portal",
                    "how to apply",
                    "vacancy",
                    "recruitment",
                ]
            ):
                continue

            if score >= 6:
                candidates[candidate] = max(score, candidates.get(candidate, 0))

    if normalized.get("application_url"):
        candidate = normalized["application_url"]
        if "euraxess.ec.europa.eu/jobs/" not in candidate:
            candidates[candidate] = max(candidates.get(candidate, 0), 12)

    return [
        candidate
        for candidate, _ in sorted(
            candidates.items(),
            key=lambda item: (-item[1], item[0]),
        )[:MAX_EXTERNAL_LINKS_PER_OFFER]
    ]


def _readable_external_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.find_all(
        ["script", "style", "svg", "nav", "footer", "noscript"]
    ):
        element.decompose()

    for element in soup.find_all(True):
        attributes = element.attrs or {}
        classes = attributes.get("class", []) or []
        if isinstance(classes, str):
            classes = [classes]
        marker = " ".join(classes) + " " + (attributes.get("id", "") or "")
        if re.search(
            r"cookie|consent|privacy-banner|breadcrumb", marker, re.IGNORECASE
        ):
            element.decompose()

    containers = soup.find_all(["main", "article", "section"])
    content = " ".join(container.get_text(" ", strip=True) for container in containers)
    if len(content) < 200:
        content = soup.get_text(" ", strip=True)

    content = clean_text(content)
    return content[:MAX_READABLE_TEXT_CHARS]


def _discover_instruction_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    labels = re.compile(
        r"required documents|how to apply|application instructions|application guide|"
        r"application requirements|admission requirements",
        re.IGNORECASE,
    )
    excluded = re.compile(
        r"login|log in|sign in|captcha|upload|submit|submission|apply now",
        re.IGNORECASE,
    )
    links = []
    for anchor in soup.find_all("a", href=True):
        label = clean_text(anchor.get_text(" ", strip=True))
        href = urljoin(base_url, anchor["href"])
        path_text = urlparse(href).path.casefold()
        if (
            label
            and labels.search(label)
            and not excluded.search(label)
            and not re.search(
                r"login|signin|sign-in|upload|captcha|submit|submission",
                path_text,
                re.IGNORECASE,
            )
            and urlparse(href).scheme in {"http", "https"}
            and href not in links
        ):
            links.append(href)
    return links[:1]


def _external_fetch_status(response: httpx.Response, readable_text: str) -> str:
    if response.status_code in {401, 403}:
        return "BLOCKED"
    if response.status_code == 429:
        return "BLOCKED"
    if re.search(r"captcha|verify you are human", readable_text[:3000], re.IGNORECASE):
        return "BLOCKED"
    if re.search(r"sign in|log in|login required", readable_text[:3000], re.IGNORECASE):
        return "LOGIN_REQUIRED"
    if not readable_text or len(readable_text) < 200:
        return "JS_REQUIRED"
    return "SUCCESS"


async def _fetch_external_page(url: str) -> dict:
    cached = EXTERNAL_PAGE_CACHE.get(url)
    if cached is not None:
        result = dict(cached)
        result["cache_status"] = "HIT"
        return result

    result = {
        "url": url,
        "final_url": url,
        "domain": urlparse(url).netloc,
        "authority_level": "EURAXESS_LINKED_INSTRUCTIONS",
        "fetch_status": "FAILED",
        "http_status": None,
        "content_type": "",
        "content_hash": "",
        "fetched_at": datetime.now(UTC).isoformat(),
        "readable_text_excerpt": "",
        "instructions_found": False,
        "requirements_found": False,
        "reason": None,
        "next_action": "MANUAL_REVIEW",
        "cache_status": "MISS",
    }
    timeout = httpx.Timeout(15.0, connect=5.0)

    async with EXTERNAL_FETCH_SEMAPHORE:
        try:
            async with httpx.AsyncClient(
                headers=get_client_headers(),
                follow_redirects=True,
                max_redirects=3,
                timeout=timeout,
            ) as client:
                response = None
                for attempt in range(2):
                    response = await client.get(url)
                    if response.status_code not in {429, 500, 502, 503, 504} or attempt:
                        break
                    await asyncio.sleep(2**attempt)

                if response is None:
                    raise httpx.RequestError("No response")
                result["final_url"] = str(response.url)
                result["domain"] = urlparse(str(response.url)).netloc
                result["http_status"] = response.status_code
                result["content_type"] = response.headers.get("content-type", "")
                if response.status_code >= 400:
                    result["fetch_status"] = (
                        "BLOCKED" if response.status_code in {401, 403} else "FAILED"
                    )
                    result["reason"] = f"HTTP {response.status_code}"
                    EXTERNAL_PAGE_CACHE[url] = dict(result)
                    return result
                readable_text = _readable_external_text(response.text)
                result["instruction_links"] = _discover_instruction_links(
                    response.text,
                    str(response.url),
                )
                result["readable_text_excerpt"] = readable_text
                result["content_hash"] = hashlib.sha256(
                    readable_text.encode()
                ).hexdigest()
                result["fetch_status"] = _external_fetch_status(response, readable_text)
                result["next_action"] = (
                    "STOP" if result["fetch_status"] == "SUCCESS" else "MANUAL_REVIEW"
                )
                EXTERNAL_PAGE_CACHE[url] = dict(result)
                return result
        except httpx.TimeoutException:
            result["reason"] = "External page fetch timed out"
        except httpx.HTTPError as exc:
            result["reason"] = str(exc)
        except Exception as exc:
            result["reason"] = str(exc)
    EXTERNAL_PAGE_CACHE[url] = dict(result)
    return result


def _document_matches(text: str) -> list[tuple[str, str]]:
    patterns = {
        "academic_cv": r"\b(?:cv|curriculum vitae|resume)\b",
        "motivation_letter": r"\bmotivation letter\b|\bcover letter\b",
        "research_statement": r"\bresearch statement\b",
        "phd_research_proposal": r"\b(?:phd|doctoral) research proposal\b|\bresearch proposal\b",
        "transcripts": r"\b(?:academic )?transcripts?\b|\bdegree and grades\b",
        "degree_certificates": r"\bdegree certificates?\b|\bdiploma(?:s)?\b|\bdegree and grades\b",
        "proof_of_english": r"\bproof of English\b|\bEnglish certificate\b",
        "referee_contacts": r"\breferee(?:s)?\b|\breferences?\b",
        "recommendation_letters": r"\brecommendation letters?\b|\breference letters?\b",
        "thesis_or_dissertation_summary": r"\b(?:thesis|dissertation) (?:summary|abstract)\b",
        "passport_or_id": r"\b(?:passport|identity document|ID document)\b",
        "mobility_declaration": r"\bmobility declaration\b",
        "application_form": r"\bapplication form\b",
    }
    return [
        (document_type, pattern)
        for document_type, pattern in patterns.items()
        if re.search(pattern, text, re.IGNORECASE)
    ]


def extract_document_requirements(source: dict) -> tuple[dict, dict]:
    requirements = {
        document_type: _empty_document_requirement() for document_type in DOCUMENT_TYPES
    }
    text = source.get("readable_text_excerpt", "")
    instruction_text = " ".join(
        sentence
        for sentence in re.split(r"(?<=[.!?])\s+", text)
        if re.search(
            r"submit|upload|application must include|required documents|application package|send your application|"
            r"please provide|provide the following|applications? should include|"
            r"(?:cv|curriculum vitae|motivation|reference|recommendation|transcript).*?(?:optional|recommended|upon request)",
            sentence,
            re.IGNORECASE,
        )
    )
    found = _document_matches(instruction_text)
    explicit = bool(found)
    for document_type, _ in found:
        excerpt = clean_text(instruction_text)[:500]
        conditional_reference = document_type == "recommendation_letters" and re.search(
            r"if .*reference letter|upon request|on request",
            instruction_text,
            re.IGNORECASE,
        )
        requirements[document_type] = {
            "status": "OPTIONAL"
            if conditional_reference
            or re.search(r"recommended|optional", instruction_text, re.IGNORECASE)
            else "REQUIRED",
            "evidence_basis": "EXPLICIT",
            "confidence": "HIGH",
            "source_url": source["final_url"],
            "source_section": source.get("source_section", "application instructions"),
            "source_excerpt": excerpt,
            "manual_review_required": False,
        }
    if not explicit:
        reason = "External application portal identified, but document requirements are not publicly verifiable."
        for requirement in requirements.values():
            requirement["source_url"] = source["final_url"]
            requirement["source_excerpt"] = reason
    return requirements, {"document_requirements_verifiable": explicit}


async def build_application_enrichment(sections: dict, normalized: dict) -> dict:
    enrichment = _application_enrichment_template()
    native_source = {
        "final_url": normalized.get("source_url", ""),
        "readable_text_excerpt": sections.get("Requirements", ""),
        "source_section": "Requirements",
    }
    native_requirements, native_summary = extract_document_requirements(native_source)
    if native_summary["document_requirements_verifiable"]:
        enrichment["document_requirements"].update(native_requirements)
        enrichment["status"] = "SUCCESS"
        enrichment["enrichment_summary"].update(native_summary)

    links = discover_application_links(sections, normalized)
    if not links:
        enrichment["enrichment_summary"]["manual_review_required"] = not native_summary[
            "document_requirements_verifiable"
        ]
        return enrichment

    enrichment["status"] = "UNAVAILABLE"
    sources = [await _fetch_external_page(links[0])]
    follow_up = sources[0].get("instruction_links", [])
    if (
        follow_up
        and sources[0].get("fetch_status") == "SUCCESS"
        and len(sources) < MAX_EXTERNAL_LINKS_PER_OFFER
    ):
        sources.append(await _fetch_external_page(follow_up[0]))
    enrichment["external_sources"] = sources
    enrichment["cache_status"] = (
        "HIT"
        if all(source.get("cache_status") == "HIT" for source in sources)
        else "MISS"
    )
    for source in sources:
        if source["fetch_status"] in {"SUCCESS", "PARTIAL"}:
            requirements, summary = extract_document_requirements(source)
            source["instructions_found"] = bool(
                re.search(
                    r"submit|upload|application must include|required documents|application package|send your application",
                    source.get("readable_text_excerpt", ""),
                    re.IGNORECASE,
                )
            )
            source["requirements_found"] = summary["document_requirements_verifiable"]
            for document_type, requirement in requirements.items():
                if requirement["status"] != "UNKNOWN":
                    enrichment["document_requirements"][document_type] = requirement
            enrichment["application_routes"]["emails"] = list(
                dict.fromkeys(
                    re.findall(
                        r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
                        source.get("readable_text_excerpt", ""),
                    )
                )
            )
            if re.search(
                r"application portal|online application|apply online",
                source.get("readable_text_excerpt", ""),
                re.IGNORECASE,
            ):
                enrichment["application_routes"]["methods"].append("online portal")
            if summary["document_requirements_verifiable"]:
                enrichment["enrichment_summary"].update(summary)
                enrichment["status"] = "SUCCESS"
                enrichment["enrichment_summary"]["manual_review_required"] = False
            elif enrichment["status"] != "SUCCESS":
                enrichment["status"] = "PARTIAL"
                enrichment["enrichment_summary"]["manual_review_required"] = True
                enrichment["enrichment_summary"]["manual_review_reasons"].append(
                    "Document requirements were not explicitly verifiable."
                )
            enrichment["enrichment_summary"]["external_portal_dependency"] = bool(
                re.search(
                    r"application portal|online application system|login|sign in|log in",
                    source.get("readable_text_excerpt", ""),
                    re.IGNORECASE,
                )
            )
            if (
                enrichment["enrichment_summary"]["external_portal_dependency"]
                and not summary["document_requirements_verifiable"]
            ):
                enrichment["enrichment_summary"]["manual_review_required"] = True
                enrichment["enrichment_summary"]["manual_review_reasons"].append(
                    "External application portal identified; document checklist requires manual review."
                )
    return enrichment


def extract_required_research_fields(text: str) -> list[str]:
    values = []
    for match in re.finditer(
        r"Research Field\s+(.*?)(?=\s+Education Level\b|\s+Skills/Qualifications\b|\s+Specific Requirements\b|\s+Languages\b|\s+Years of Research Experience\b|$)",
        text,
        re.IGNORECASE,
    ):
        value = clean_text(match.group(1))
        if value.casefold() != "all" and value:
            values.extend(extract_research_fields(f"Research Field {value}"))
    return list(dict.fromkeys(values))


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------


def determine_funding_status(
    offer_description: str,
    additional_information: str,
    job_information: dict,
) -> str:

    combined = " ".join(
        [
            offer_description,
            additional_information,
            job_information.get(
                "funding_framework",
                "",
            ),
        ]
    ).lower()

    if re.search(
        r"\bfully funded\b"
        r"|\bfully-funded\b"
        r"|\bdoctoral scholarship\b"
        r"|\bfully funded phd\b",
        combined,
    ):
        return "FULLY_FUNDED"

    if re.search(
        r"\bself[- ]funded\b",
        combined,
    ):
        return "SELF_FUNDED"

    if re.search(
        r"\bpartially funded\b"
        r"|\bpartially-funded\b",
        combined,
    ):
        return "PARTIALLY_FUNDED"

    return "FUNDING_UNCLEAR"


# ---------------------------------------------------------------------------
# Requirement extraction
# ---------------------------------------------------------------------------


def extract_requirements(
    requirements: str,
    additional_information: str,
    offer_description: str,
) -> dict:

    combined = " ".join(
        [
            requirements,
            additional_information,
            offer_description,
        ]
    )

    education = []

    degree_patterns = [
        r"Master(?:'s)? degree[^.]*",
        r"Masters degree[^.]*",
        r"Master Degree[^.]*",
        r"Biomedical Engineering[^.]*",
    ]

    for pattern in degree_patterns:
        for match in re.findall(
            pattern,
            combined,
            re.IGNORECASE,
        ):
            value = clean_text(match)

            if value and value not in education:
                education.append(value)

    languages = []

    english_match = re.search(
        r"(excellent[^.]*English[^.]*"
        r"|English[^.]*(?:TOEFL|IELTS)[^.]*)",
        combined,
        re.IGNORECASE,
    )

    if english_match:
        languages.append(clean_text(english_match.group(1)))

    mobility = []

    mobility_patterns = [
        r"cannot have resided[^.]*",
        r"cannot have previously obtained a PhD[^.]*",
    ]

    for pattern in mobility_patterns:
        match = re.search(
            pattern,
            combined,
            re.IGNORECASE,
        )

        if match:
            mobility.append(clean_text(match.group(0)))

    language_details = []
    for match in re.finditer(
        r"Languages\s+([A-Za-z-]+)(?:\s+Level\s+([^\s]+))?",
        requirements,
        re.IGNORECASE,
    ):
        language_details.append(
            {
                "language": clean_text(match.group(1)),
                "level": clean_text(match.group(2) or ""),
            }
        )

    specific_requirements = []
    specific_match = re.search(
        r"Specific Requirements\s+(.*?)(?=\s+Languages\b|\s+Research Field\b|$)",
        requirements,
        re.IGNORECASE,
    )
    if specific_match:
        specific_requirements.append(clean_text(specific_match.group(1)))

    years_of_research_experience = first_match(
        r"Years of Research Experience\s+(.*?)(?=\s+Internal Application form|$)",
        requirements,
    )

    return {
        "education_requirements": education,
        "language_requirements": languages,
        "geographic_mobility_requirements": mobility,
        "language_details": language_details,
        "specific_requirements": specific_requirements,
        "years_of_research_experience": years_of_research_experience,
    }


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def normalize_job(
    job_id: str,
    url: str,
    sections: dict,
    html: str = "",
) -> dict:

    job_information = parse_job_information(
        sections.get(
            "Job Information",
            "",
        )
    )

    location = parse_location(
        sections.get(
            "Work Location(s)",
            "",
        )
    )

    contact = parse_contact(
        sections.get(
            "Contact",
            "",
        )
    )

    offer_description = sections.get(
        "Offer Description",
        "",
    )

    requirements = sections.get(
        "Requirements",
        "",
    )

    additional_information = sections.get(
        "Additional Information",
        "",
    )

    application_text = sections.get(
        "Where to apply",
        "",
    )

    full_text = "\n".join(
        value
        for value in [
            sections.get(
                "Job Information",
                "",
            ),
            offer_description,
            sections.get(
                "Research Tasks",
                "",
            ),
            requirements,
            application_text,
            additional_information,
        ]
        if value
    )

    candidate_text = full_text

    candidate_match = re.search(
        r"\bideal candidate\b",
        full_text,
        re.IGNORECASE,
    )

    if candidate_match:
        candidate_text = full_text[
            candidate_match.start() : candidate_match.start() + 1800
        ]

    eligibility = extract_requirements(
        requirements,
        additional_information,
        offer_description,
    )

    funding_status = determine_funding_status(
        offer_description,
        additional_information,
        job_information,
    )

    title = extract_title(html)

    education_requirements = extract_education_requirements(full_text)

    experience_requirements = extract_experience_requirements(candidate_text)

    technical_skills = extract_required_technical_skills(candidate_text)

    supervisor = extract_supervisor(full_text)
    application = extract_application_details(application_text)
    additional = extract_additional_sections(additional_information)
    contract = extract_contract_and_compensation(full_text)
    application_forms = extract_application_forms(requirements)
    organization = job_information.get("organization") or location.get(
        "organization", ""
    )
    if location.get("state_province", "").casefold() == "none":
        location["state_province"] = ""
    application_url = next(
        (
            candidate
            for candidate in application["urls"]
            if "euraxess.ec.europa.eu/jobs/" not in candidate
        ),
        url,
    )
    work_location = {
        "organization": location.get("organization", ""),
        "country": job_information.get("country", ""),
        "state_province": location.get("state_province", ""),
        "city": location.get("city", ""),
        "postal_code": location.get("postal_code", ""),
        "street": location.get("street", ""),
        "number_of_positions": location.get("number_of_positions", ""),
    }

    return {
        "opportunity_type": "phd",
        "title": title,
        "organization": organization,
        "department": job_information.get(
            "department",
            "",
        ),
        "country": job_information.get(
            "country",
            "",
        ),
        "city": location.get(
            "city",
            "",
        ),
        "state_province": location.get("state_province", ""),
        "postal_code": location.get("postal_code", ""),
        "street": location.get("street", ""),
        "work_locations": [work_location],
        "number_of_positions": location.get("number_of_positions", ""),
        "organization_websites": [contact["contact_website"]]
        if contact.get("contact_website")
        else [],
        "location": clean_text(
            " ".join(
                filter(
                    None,
                    [
                        location.get("street"),
                        location.get("city"),
                        job_information.get("country"),
                    ],
                )
            )
        ),
        "research_fields": job_information.get(
            "research_fields",
            [],
        ),
        "required_research_fields": extract_required_research_fields(requirements),
        "researcher_profile": job_information.get(
            "researcher_profile",
            "",
        ),
        "position_type": job_information.get(
            "position_type",
            "",
        ),
        "posted_at": "",
        "application_deadline": job_information.get(
            "application_deadline_raw",
            "",
        ),
        "start_date": job_information.get(
            "start_date_raw",
            "",
        ),
        "contract_type": job_information.get(
            "contract_type",
            "",
        ),
        "employment_status": job_information.get(
            "employment_status",
            "",
        ),
        "hours_per_week": job_information.get("hours_per_week", ""),
        "contract_duration": contract["contract_duration"],
        "contract_duration_months": first_match(
            r"(\d{1,3})-month\s+(?:employment contract|contract)",
            full_text,
        ),
        "funding_framework": job_information.get(
            "funding_framework",
            "",
        ),
        "funding_type": "",
        "eu_research_framework_funding": job_information.get("eu_funding_flag", ""),
        "funding_status": funding_status,
        "salary_details": contract["salary_details"],
        "funding_details": (
            offer_description + "\n\n" + additional_information
        ).strip(),
        "reference_number": job_information.get(
            "reference_number",
            "",
        ),
        "grant_number": job_information.get(
            "grant_number",
            "",
        ),
        "offer_description_raw": offer_description,
        "requirements_raw": requirements,
        "where_to_apply_raw": application_text,
        "additional_information_raw": additional_information,
        "work_locations_raw": sections.get("Work Location(s)", ""),
        "contact_raw": sections.get("Contact", ""),
        "job_information_raw": sections.get("Job Information", ""),
        "research_tasks": extract_numbered_tasks(offer_description),
        "required_experience": (experience_requirements),
        "required_technical_skills": (technical_skills),
        "language_requirements": (eligibility["language_requirements"]),
        "language_details": eligibility["language_details"],
        "education_requirements": (education_requirements),
        "eligibility_requirements": [additional["eligibility_requirements"]]
        if additional["eligibility_requirements"]
        else [],
        "specific_requirements": eligibility["specific_requirements"],
        "years_of_research_experience": eligibility["years_of_research_experience"],
        "geographic_mobility_requirements": (
            eligibility["geographic_mobility_requirements"]
        ),
        "supervisor": supervisor,
        "contact_name": contact.get("contact_name", ""),
        "contact_email": contact.get(
            "contact_email",
            "",
        ),
        "contact_phone": contact.get(
            "contact_phone",
            "",
        ),
        "contact_city": contact.get("contact_city", ""),
        "contact_state_province": contact.get("contact_state_province", ""),
        "application_email": application["emails"][0]
        if application["emails"]
        else contact.get("contact_email", ""),
        "application_url": application_url,
        "required_documents": [],
        "application_forms": application_forms,
        "internal_application_forms": application_forms,
        "benefits": additional["benefits"],
        "selection_process": additional["selection_process"],
        "additional_comments": additional["additional_comments"],
        "source": "EURAXESS",
        "source_url": url,
        "normalized_url": url,
        "fingerprint": (f"euraxess:{job_id}"),
        "job_id": job_id,
        "euraxess_metadata": {
            "research_infrastructure": job_information.get(
                "research_infrastructure", ""
            ),
            "eu_funding_flag": job_information.get("eu_funding_flag", ""),
            "contact_website": contact.get("contact_website", ""),
            "raw_application_text": application_text,
        },
        "raw_source_data": sections,
    }


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "phd-collector",
    }


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------


@app.get("/profiles")
def profiles():
    return {
        "status": "ok",
        "profiles": load_search_profiles(),
    }


# ---------------------------------------------------------------------------
# SEARCH
# ---------------------------------------------------------------------------


@app.post("/search")
async def search(
    request: SearchRequest,
):

    # ---------------------------------------------------------
    # Convert human-readable filters to EURAXESS IDs
    # ---------------------------------------------------------

    country_ids = _filter_ids(
        request.countries,
        COUNTRY_IDS,
        "countries",
    )

    research_field_ids = _filter_ids(
        request.research_fields,
        RESEARCH_FIELD_IDS,
        "research fields",
    )

    # ---------------------------------------------------------
    # Clean and deduplicate keywords
    # ---------------------------------------------------------

    keywords = list(
        dict.fromkeys(
            keyword.strip() for keyword in request.keywords if keyword.strip()
        )
    )

    # Empty keyword means "no keyword filter".
    searches = keywords or [""]

    # ---------------------------------------------------------
    # Result state
    # ---------------------------------------------------------

    job_urls = set()

    pages_fetched = 0

    searches_performed = 0

    # Keep a useful record of exactly what was searched.
    search_operations = []

    filters_applied = {
        "positions": ["php_positions"],
        "countries": country_ids,
        "research_fields": research_field_ids,
    }

    # ---------------------------------------------------------
    # Perform EURAXESS searches
    # ---------------------------------------------------------

    try:
        with httpx.Client(
            headers=get_client_headers(),
            follow_redirects=True,
            timeout=30.0,
        ) as client:
            for keyword in searches:
                # =========================================================
                # CASE 1:
                # No country and no research field.
                #
                # Just perform the keyword search.
                # =========================================================

                if not country_ids and not research_field_ids:
                    urls, fetched, _ = _search_euraxess(
                        client,
                        keyword,
                        [],
                        [],
                        request.max_results,
                    )

                    job_urls.update(urls)

                    pages_fetched += fetched

                    searches_performed += 1

                    search_operations.append(
                        {
                            "keyword": keyword,
                            "country": None,
                            "research_field": None,
                            "result_count": len(urls),
                        }
                    )

                    continue

                # =========================================================
                # CASE 2:
                # Countries only.
                #
                # country1 OR country2 OR country3
                # =========================================================

                if country_ids and not research_field_ids:
                    for country_id in country_ids:
                        urls, fetched, _ = _search_euraxess(
                            client,
                            keyword,
                            [country_id],
                            [],
                            request.max_results,
                        )

                        job_urls.update(urls)

                        pages_fetched += fetched

                        searches_performed += 1

                        search_operations.append(
                            {
                                "keyword": keyword,
                                "country_id": country_id,
                                "research_field_id": None,
                                "result_count": len(urls),
                            }
                        )

                    continue

                # =========================================================
                # CASE 3:
                # Research fields only.
                #
                # field1 OR field2 OR field3
                # =========================================================

                if not country_ids and research_field_ids:
                    for field_id in research_field_ids:
                        urls, fetched, _ = _search_euraxess(
                            client,
                            keyword,
                            [],
                            [field_id],
                            request.max_results,
                        )

                        job_urls.update(urls)

                        pages_fetched += fetched

                        searches_performed += 1

                        search_operations.append(
                            {
                                "keyword": keyword,
                                "country_id": None,
                                "research_field_id": field_id,
                                "result_count": len(urls),
                            }
                        )

                    continue

                # =========================================================
                # CASE 4:
                # Countries + research fields.
                #
                # Search each country and field independently, then UNION
                # the results to avoid unreliable combined EURAXESS filters.
                # =========================================================

                for country_id in country_ids:
                    urls, fetched, _ = _search_euraxess(
                        client,
                        keyword,
                        [country_id],
                        [],
                        request.max_results,
                    )

                    job_urls.update(urls)

                    pages_fetched += fetched

                    searches_performed += 1

                    search_operations.append(
                        {
                            "keyword": keyword,
                            "country_id": country_id,
                            "research_field_id": None,
                            "result_count": len(urls),
                        }
                    )

                for field_id in research_field_ids:
                    urls, fetched, _ = _search_euraxess(
                        client,
                        keyword,
                        [],
                        [field_id],
                        request.max_results,
                    )

                    job_urls.update(urls)

                    pages_fetched += fetched

                    searches_performed += 1

                    search_operations.append(
                        {
                            "keyword": keyword,
                            "country_id": None,
                            "research_field_id": field_id,
                            "result_count": len(urls),
                        }
                    )

    except (
        httpx.HTTPError,
        RuntimeError,
    ) as exc:
        raise HTTPException(
            status_code=502,
            detail=(f"EURAXESS request failed: {exc}"),
        )

    # ---------------------------------------------------------
    # Final deterministic result set
    # ---------------------------------------------------------

    sorted_urls = sorted(job_urls)[: request.max_results]

    # ---------------------------------------------------------
    # Return result
    # ---------------------------------------------------------

    return {
        "status": "ok",
        "source": "EURAXESS",
        "search_url": EURAXESS_SEARCH_URL,
        "result_count": len(sorted_urls),
        "job_urls": sorted_urls,
        "filters_requested": {
            "countries": request.countries,
            "research_fields": (request.research_fields),
            "keywords": request.keywords,
        },
        "pages_fetched": pages_fetched,
        "searches_performed": (searches_performed),
        "search_operations": (search_operations),
        "filters_applied": filters_applied,
    }


# ---------------------------------------------------------------------------
# Search by saved profile
# ---------------------------------------------------------------------------


@app.post("/search/profile/{profile_id}")
async def search_profile(
    profile_id: str,
):

    profile = next(
        (
            candidate
            for candidate in load_search_profiles()
            if candidate.get("id") == profile_id
        ),
        None,
    )

    if profile is None:
        raise HTTPException(
            status_code=404,
            detail=(f"Search profile not found: {profile_id}"),
        )

    if not profile.get(
        "enabled",
        False,
    ):
        raise HTTPException(
            status_code=400,
            detail=(f"Search profile is disabled: {profile_id}"),
        )

    request = SearchRequest(
        research_fields=profile.get(
            "research_fields",
            [],
        ),
        countries=profile.get(
            "countries",
            [],
        ),
        keywords=profile.get(
            "keywords",
            [],
        ),
        max_results=profile.get(
            "max_results",
            50,
        ),
    )

    return await search(request)


# ---------------------------------------------------------------------------
# Get individual EURAXESS job
# ---------------------------------------------------------------------------


@app.get("/job/{job_id}")
async def get_job(
    job_id: str,
):

    if not job_id.isdigit():
        raise HTTPException(
            status_code=400,
            detail="job_id must be numeric",
        )

    url = f"{EURAXESS_JOB_URL}/{job_id}"

    try:
        async with httpx.AsyncClient(
            headers=get_client_headers(),
            follow_redirects=True,
            timeout=30.0,
        ) as client:
            response = await client.get(url)

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")

                if retry_after:
                    try:
                        await __import__("asyncio").sleep(
                            min(
                                float(retry_after),
                                30.0,
                            )
                        )
                    except ValueError:
                        pass

                response = await client.get(url)

            response.raise_for_status()

    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=(f"EURAXESS job request failed: {exc}"),
        )

    sections = extract_sections(response.text)

    normalized = normalize_job(
        job_id=job_id,
        url=str(response.url),
        sections=sections,
        html=response.text,
    )

    if external_application_enrichment_enabled():
        normalized["application_enrichment"] = await build_application_enrichment(
            sections,
            normalized,
        )

    return normalized
