#!/usr/bin/env python3

import requests
import serial
from serial.serialutil import SerialException
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service  # <-- ADDED
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import time
import logging
import logging.handlers
import socket
import glob
from urllib.parse import urlsplit, urlunsplit
from config import home_url, api_base_url, cookie_domain, username, password, reload_interval, load_interval, zoom_level, shift, internal_ip, log_file_path

# Configure logging to both console and file with WatchedFileHandler
log_handler = logging.handlers.WatchedFileHandler(log_file_path)
log_handler.setLevel(logging.INFO)
log_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
log_handler.setFormatter(log_formatter)

logging.getLogger().addHandler(log_handler)
logging.getLogger().setLevel(logging.INFO)



SESSION_REFRESH_INTERVAL = 1800  # re-authenticate every 30 minutes
KIOSK_PAGE_LIMIT_SECONDS = 60

_last_auth_time = 0


def kiosk_check_in_url(data):
    """Open a SIMS card scan on the kiosk check-in page; leave other scans as they are."""
    parts = urlsplit(data)
    if parts.scheme not in ("http", "https") or parts.path != "/check-in":
        return data
    return urlunsplit(parts._replace(path="/kiosk/check-in"))


def should_return_home(now, last_scan_time, last_change_time, idle_seconds):
    """Wait idle_seconds after the last scan or screen change, so a result
    shown late still gets its full time; never hold a page past the limit."""
    idle_since = max(last_scan_time, last_change_time)
    return (
        now - idle_since >= idle_seconds
        or now - last_scan_time >= KIOSK_PAGE_LIMIT_SECONDS
    )


def api_login(driver):
    """Authenticate via API and inject session cookie into browser."""
    global _last_auth_time
    try:
        resp = requests.post(
            f"{api_base_url}/api/v1/auth/login",
            json={"username": username, "password": password},
            timeout=10,
        )
        resp.raise_for_status()
        session_cookie = resp.cookies.get("sims_session")
        if not session_cookie:
            logging.error("No sims_session cookie in login response.")
            return False
        current = driver.current_url
        if not current or current == "data:," or cookie_domain not in current:
            driver.get(api_base_url)
        driver.delete_cookie("sims_session")
        driver.add_cookie({
            "name": "sims_session",
            "value": session_cookie,
            "domain": cookie_domain,
            "path": "/",
            "httpOnly": True,
            "secure": api_base_url.startswith("https"),
        })
        _last_auth_time = time.time()
        logging.info("Authenticated via API, session cookie injected.")
        return True
    except Exception as e:
        logging.error("API login failed: %s", e)
        return False


def ensure_session(driver):
    """Re-authenticate if session is likely near expiry."""
    if time.time() - _last_auth_time >= SESSION_REFRESH_INTERVAL:
        api_login(driver)

# Function to set zoom level
def set_zoom(driver, level):
    driver.execute_script(f"document.body.style.zoom='{level}%'")

# Function to shift content to the left by a specified percent
def shift_content_left(driver, shift_percent):
    driver.execute_script(f"document.body.style.transform = 'translateX(-{shift_percent}%';")

# Function to prevent text selection
def prevent_text_selection(driver):
    css_id = "prevent-text-selection"
    if not driver.execute_script(f"return document.getElementById('{css_id}') !== null;"):
        css = f"""
        <style id="{css_id}">
        * {{
            -webkit-user-select: none !important;
            -moz-user-select: none !important;
            -ms-user-select: none !important;
            user-select: none !important;
            -webkit-touch-callout: none !important;
        }}
        </style>
        """
        driver.execute_script("document.head.insertAdjacentHTML('beforeend', arguments[0])", css)
        logging.info("Text selection prevention CSS added.")

# Function to check network readiness
def is_network_ready(host, port=80, timeout=3):
    """
    Check network connectivity by attempting to reach a specified host and port.
    Default port is 80.
    """
    try:
        logging.info(f"Checking network readiness for host {host}:{port}")
        socket.setdefaulttimeout(timeout)
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect((host, port))
        logging.info("Network is ready")
        return True
    except socket.error as ex:
        logging.error(f"Network is not ready: {ex}")
        return False

# Function to inject CSS to prevent back navigation
def prevent_back_gesture(driver):
    css_id = "prevent-back-gesture"
    # Check if the CSS is already added
    if not driver.execute_script(f"return document.getElementById('{css_id}') !== null;"):
        css = f"""
        <style id="{css_id}">
        html, body {{
          overscroll-behavior-x: none;
        }}
        </style>
        """
        driver.execute_script("document.head.insertAdjacentHTML('beforeend', arguments[0])", css)
        logging.info("Back gesture prevention CSS added.")

# Function to handle barcode scan and URL loading
def capture_output_from_2d_scanner():
    last_scan_time = time.time()
    last_load_time = 0  # Initialize last_load_time
    last_change_time = 0  # Last time the page content changed
    last_page_source = None  # Initialize last_page_source
    driver = None  # Initialize driver variable
    ser = None  # Initialize serial port variable

    try:
        options = Options()
        options.add_argument("--start-maximized")  # Maximize the window
        options.add_argument("--kiosk")  # Launch browser in kiosk mode
        options.add_argument("--disable-extensions")  # Disable extensions
        options.add_argument("--disable-popup-blocking")  # Disable popup blocking
        options.add_experimental_option("excludeSwitches", ["enable-automation"])  # Exclude enable-automation switch
        options.add_argument("--disable-infobars")  # Disable infobars

        # Disable password saving prompt
        prefs = {
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False
        }
        options.add_experimental_option("prefs", prefs)

        # >>> IMPORTANT: explicitly use Chromium + chromedriver on Raspberry Pi
        options.binary_location = "/usr/bin/chromium"           # Chromium browser binary
        service = Service("/usr/bin/chromedriver")              # Matching ChromeDriver binary

        driver = webdriver.Chrome(service=service, options=options)

        api_login(driver)

        # Load the initial webpage
        while True:
            try:
                driver.get(home_url)
                prevent_back_gesture(driver)  # Add CSS to prevent back navigation on initial load
                prevent_text_selection(driver)  # Add CSS to prevent text selection
                break
            except Exception as e:
                logging.error("Failed to load home URL: %s", e)
                logging.info("Retrying to load home URL...")
                time.sleep(10)

        set_zoom(driver, zoom_level)
        shift_content_left(driver, shift)

        while True:
            # Find available serial devices
            serial_ports = glob.glob('/dev/ttyACM*')

            if not serial_ports:
                logging.error("No serial devices found.")
                time.sleep(10)  # Wait before retrying to find serial devices
                continue

            # Retry opening serial port until success
            for port in serial_ports:
                try:
                    ser = serial.Serial(port, baudrate=9600, timeout=1)
                    logging.info(f"Connected to serial port: {port}")
                    break
                except SerialException as e:
                    logging.error("Unable to open serial port %s: %s", port, e)
                    ser = None

            if ser is None:
                logging.error("Failed to connect to any serial port.")
                time.sleep(10)  # Wait before retrying to find serial devices
                continue

            while True:
                try:
                    data = ser.readline().decode('utf-8').strip()
                    if data:
                        logging.info("Barcode: %s", data)
                        print("Barcode:", data)  # Also print to console

                        # Check network readiness before processing barcode scan
                        while not is_network_ready(internal_ip):
                            logging.info("Network not ready. Retrying...")
                            time.sleep(10)

                        ensure_session(driver)

                        try:
                            # Passed as an argument so a quote in the scan cannot break the script.
                            driver.execute_script(
                                "window.open(arguments[0], '_self');",
                                kiosk_check_in_url(data),
                            )
                            prevent_back_gesture(driver)  # Add CSS to prevent back navigation after opening new URL
                            prevent_text_selection(driver)  # Add CSS to prevent text selection after new URL

                            # Wait for URL redirection
                            WebDriverWait(driver, 10).until(EC.url_changes(home_url))

                            current_url = driver.current_url
                            logging.info("Current URL: %s", current_url)

                            set_zoom(driver, zoom_level)  # Set zoom level after each URL execution
                            shift_content_left(driver, shift)  # Shift content to the left by specified percent

                            # Reset the reload timer after a barcode scan
                            last_scan_time = time.time()
                            last_load_time = time.time()  # Reset the reload timer on QR code scan

                        except Exception as e:
                            logging.error("Failed to process barcode scan: %s", e)

                    # Check if it's been reload_interval seconds since the last page load
                    if time.time() - last_load_time >= reload_interval:
                        ensure_session(driver)
                        driver.refresh()
                        set_zoom(driver, zoom_level)  # Set zoom level after page refresh
                        shift_content_left(driver, shift)  # Shift content to the left by specified percent
                        prevent_back_gesture(driver)  # Add CSS to prevent back navigation after refresh
                        prevent_text_selection(driver)  # Add CSS to prevent text selection after refresh
                        last_load_time = time.time()
                        logging.info(f"Reloaded home URL after {reload_interval} seconds of inactivity.")

                    # Check if it's been load_interval seconds since the last scan or screen change
                    if should_return_home(
                        time.time(), last_scan_time, last_change_time, load_interval
                    ):
                        # Load home URL after load_interval seconds of inactivity
                        if driver.current_url != home_url:
                            ensure_session(driver)
                            driver.get(home_url)
                            set_zoom(driver, zoom_level)  # Set zoom level after loading home URL
                            shift_content_left(driver, shift)  # Shift content to the left by specified percent
                            prevent_back_gesture(driver)  # Add CSS to prevent back navigation after loading home URL
                            prevent_text_selection(driver)  # Add CSS to prevent text selection after loading home URL
                            last_load_time = time.time()  # Update last_load_time
                            logging.info(f"Loaded home URL after {load_interval} seconds of inactivity.")

                    # Check if the page has been modified
                    page_source = driver.page_source
                    if page_source != last_page_source:
                        set_zoom(driver, zoom_level)  # Set zoom level after any change in the page
                        shift_content_left(driver, shift)  # Shift content to the left by specified percent
                        prevent_back_gesture(driver)  # Add CSS to prevent back navigation after page source change
                        prevent_text_selection(driver)  # Add CSS to prevent text selection after page change
                        last_page_source = page_source
                        last_change_time = time.time()

                except SerialException as e:
                    logging.error("Serial port error: %s", e)
                    logging.info("Retrying to read from serial port...")
                    time.sleep(5)  # Wait before retrying to read from serial port
                    break  # Break the inner loop to reconnect the serial port

    except SerialException as e:
        logging.error("Unable to open serial port: %s", e)
    except KeyboardInterrupt:
        pass
    finally:
        if ser is not None:
            ser.close()
        if driver is not None:
            driver.quit()

# Run the function
if __name__ == "__main__":
    capture_output_from_2d_scanner()
