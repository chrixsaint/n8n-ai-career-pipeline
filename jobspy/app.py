from fastapi import FastAPI
from jobspy import scrape_jobs

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


def detect_indeed_country(location: str) -> str:
    """
    Convert the country portion of the search location into
    the country name expected by JobSpy's Indeed scraper.
    """

    text = str(location or "").strip().lower()

    country_map = {
        "austria": "Austria",
        "belgium": "Belgium",
        "denmark": "Denmark",
        "finland": "Finland",
        "france": "France",
        "germany": "Germany",
        "greece": "Greece",
        "hungary": "Hungary",
        "ireland": "Ireland",
        "italy": "Italy",
        "luxembourg": "Luxembourg",
        "netherlands": "Netherlands",
        "norway": "Norway",
        "poland": "Poland",
        "portugal": "Portugal",
        "romania": "Romania",
        "spain": "Spain",
        "sweden": "Sweden",
        "switzerland": "Switzerland",
        "uk": "UK",
        "united kingdom": "UK",
        "usa": "USA",
        "united states": "USA",
        "canada": "Canada",
        "australia": "Australia",
        "india": "India",
        "japan": "Japan",
        "singapore": "Singapore",
    }

    for key, value in country_map.items():
        if key in text:
            return value

    # JobSpy uses USA as its default Indeed country.
    return "USA"


@app.get("/search")
def search(
    site_name: str = "linkedin,indeed",
    search_term: str = "software engineer",
    location: str = "Bucharest, Romania",
    results_wanted: int = 20,
    hours_old: int = 24,
    linkedin_fetch_description: bool = True,
    country_indeed: str = "",
):
    """
    Dynamic JobSpy search endpoint.

    Examples:

    LinkedIn only:
    /search?site_name=linkedin&...

    Indeed only:
    /search?site_name=indeed&...

    Both:
    /search?site_name=linkedin,indeed&...
    """

    sites = [
        site.strip().lower()
        for site in str(site_name).split(",")
        if site.strip()
    ]

    # Remove duplicates while preserving order.
    sites = list(dict.fromkeys(sites))

    # Keep only sites supported by this workflow.
    allowed_sites = {
        "linkedin",
        "indeed",
    }

    sites = [
        site
        for site in sites
        if site in allowed_sites
    ]

    if not sites:
        sites = ["linkedin", "indeed"]

    # Indeed requires an Indeed country.
    # If n8n doesn't provide one, derive it from the search location.
    indeed_country = (
        str(country_indeed).strip()
        if country_indeed
        else detect_indeed_country(location)
    )

    scrape_kwargs = {
        "site_name": sites,
        "search_term": search_term,
        "location": location,
        "results_wanted": results_wanted,
        "hours_old": hours_old,
    }

    # Only add the LinkedIn-specific option when LinkedIn
    # is actually being searched.
    if "linkedin" in sites:
        scrape_kwargs["linkedin_fetch_description"] = (
            linkedin_fetch_description
        )

    # Only add Indeed-specific country when Indeed is searched.
    if "indeed" in sites:
        scrape_kwargs["country_indeed"] = indeed_country

    jobs = scrape_jobs(**scrape_kwargs)

    return jobs.fillna("").to_dict(orient="records")
