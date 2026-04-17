"""WebDriver setup and page interaction utilities.

Provides setup_driver (Chrome options), wait_for_page_load,
switch_to_form (iframe vs direct based on CompanyProfile),
and capture_screenshot for error diagnostics.
"""

import logging
from datetime import datetime, timezone

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from autofill.companies import CompanyProfile

logger = logging.getLogger(__name__)


def setup_driver() -> WebDriver:
    """Create Chrome WebDriver with --start-maximized."""
    options = Options()
    options.add_argument("--start-maximized")
    driver = webdriver.Chrome(options=options)
    logger.info("Chrome WebDriver initialized with --start-maximized")
    return driver


def wait_for_page_load(driver: WebDriver, timeout: int = 15) -> None:
    """Wait for page to finish loading.

    Polls ``document.readyState`` until it equals ``'complete'``
    or *timeout* seconds elapse.
    """
    WebDriverWait(driver, timeout).until(
        lambda d: d.execute_script("return document.readyState") == "complete"
    )
    logger.debug("Page load complete")


def switch_to_form(
    driver: WebDriver, profile: CompanyProfile, timeout: int = 15
) -> None:
    """Switch into the company's form context.

    If the company profile uses an iframe (e.g. Datadog with
    ``#grnhse_iframe``), wait for the iframe element, scroll it into
    view, and switch the driver context into it.

    If the profile does not use an iframe (e.g. Grafana), this is a
    no-op.

    Raises ``TimeoutException`` if the iframe is not found within
    *timeout* seconds.
    """
    if not profile.uses_iframe:
        logger.debug(
            "%s does not use iframe — no context switch needed",
            profile.display_name,
        )
        return

    iframe_id = profile.iframe_id
    logger.info(
        "Waiting up to %ds for iframe '%s' (%s)",
        timeout,
        iframe_id,
        profile.display_name,
    )

    iframe = WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((By.ID, iframe_id))
    )
    # Scroll with offset to clear Datadog's sticky nav bar (~60px)
    driver.execute_script(
        "arguments[0].scrollIntoView(true);"
        "window.scrollBy(0, -80);",
        iframe,
    )
    driver.switch_to.frame(iframe)
    logger.info("Switched into iframe '%s'", iframe_id)


def capture_screenshot(driver: WebDriver) -> str | None:
    """Save a screenshot for error diagnostics.

    The file is written to the current directory as
    ``error_screenshot_{timestamp}.png`` where *timestamp* is a
    UTC datetime string (e.g. ``20240115_143022``).

    Returns the file path on success, or ``None`` if the screenshot
    could not be saved.
    """
    try:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = f"error_screenshot_{timestamp}.png"
        driver.save_screenshot(path)
        logger.info("Screenshot saved to %s", path)
        return path
    except Exception:
        logger.exception("Failed to capture screenshot")
        return None
