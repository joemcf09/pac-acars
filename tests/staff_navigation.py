"""Browser interactions with the Staff workspace disclosure navigation."""
from playwright.sync_api import expect


def show_staff_navigation(page):
    workspace = page.locator("#staffRoot .staff-workspace")
    toggle = workspace.locator(".staff-menu-toggle")
    expect(toggle).to_be_visible(timeout=30000)
    # Playwright can return from a resize before the workspace handles the media
    # query change. Wait for that handler so a desktop auto-open isn't toggled shut.
    mobile = page.evaluate('matchMedia("(max-width: 840px)").matches')
    expect(workspace).to_have_attribute("data-mobile", str(mobile).lower())
    menu = workspace.locator("#staffNav")
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    expect(menu).to_be_visible()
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
