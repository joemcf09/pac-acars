"""Browser interactions with the Staff workspace disclosure navigation."""
from playwright.sync_api import expect


def show_staff_navigation(page):
    menu = page.locator("#staffNav")
    expect(page.locator(".staff-menu-toggle")).to_be_visible(timeout=30000)
    if not menu.is_visible():
        page.locator(".staff-menu-toggle").click()
    return menu


def open_staff_group(page, label):
    menu = show_staff_navigation(page)
    button = menu.locator(f'[data-sg="{label}"]')
    if button.get_attribute("aria-expanded") != "true":
        button.click()


def staff_page_link(page, entry):
    menu = show_staff_navigation(page)
    link = menu.locator(f'[data-st="{entry}"]')
    if not link.is_visible():
        link.locator("xpath=ancestor::section[1]").locator("[data-staff-group]").click()
    return link


def open_staff_page(page, entry):
    staff_page_link(page, entry).click()
    expect(page.locator(".staff-breadcrumb [aria-current=page]")).to_be_visible()
    expect(page.locator("#staffNav").locator(f'[data-st="{entry}"]')).to_have_attribute("aria-current", "page")
