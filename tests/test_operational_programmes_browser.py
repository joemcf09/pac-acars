"""Staff tour/rotation management workflow in desktop and mobile Chromium."""
from staff_navigation import open_staff_page

import os, shutil, sys, tempfile
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def assert_programme_layout(page, panel, design, width, kind):
    navigation = page.locator("header.pac-nav-v2")
    expect(navigation).to_have_count(1)
    expect(navigation).to_be_in_viewport()
    navigation.get_by_role("link", name="Pagani Air Cargo home").click(trial=True)
    heading = panel.get_by_role("heading", name="Tours & Rotations", exact=True)
    action = panel.get_by_role("button", name=f"Create {kind}", exact=True)
    expect(heading).to_be_visible()
    expect(action).to_be_visible()
    bounds = panel.bounding_box()
    for control in (heading, action):
        box = control.bounding_box()
        assert bounds["x"] <= box["x"] <= box["x"] + box["width"] <= bounds["x"] + bounds["width"]
        assert bounds["y"] <= box["y"] <= box["y"] + box["height"] <= bounds["y"] + bounds["height"]
    header = navigation.bounding_box()
    rail = design == "loadsheet" and width > 960
    if rail:
        assert header["x"] + header["width"] <= bounds["x"]
    else:
        assert header["y"] + header["height"] <= bounds["y"]
    assert page.locator("header").evaluate_all("""headers => headers
        .filter(node => node.getClientRects().length && getComputedStyle(node).position === 'fixed')
        .every(node => node.matches('header.pac-nav-v2'))""")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert panel.evaluate("node => node.scrollWidth <= node.clientWidth + 1")


def check_programme_navigation(browser, base):
    for design in ("loadsheet", "classic"):
        for theme in ("light", "dark"):
            with browser.new_context(base_url=base, viewport={"width": 1440, "height": 960}) as context:
                context.add_init_script(f"""localStorage.setItem('pac-consent', '1');
                    localStorage.setItem('pac-design', '{design}'); localStorage.setItem('pac-theme', '{theme}');""")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": "Programme-Staff-123"}).ok
                page = context.new_page()
                page.goto("/#staff")
                open_staff_page(page, "programmes")
                expect(page.locator("html")).to_have_attribute("data-design", design)
                expect(page.locator("html")).to_have_attribute("data-theme", theme)
                panel = page.locator(".programme-management")
                nav = page.locator("header.pac-nav-v2")
                dialog = panel.locator("dialog")
                for width in (1440, 900, 390):
                    page.set_viewport_size({"width": width, "height": 960 if width > 960 else 844})
                    for tab, kind in (("Tours", "tour"), ("Legacy Rotations", "rotation")):
                        panel.get_by_role("tab", name=tab, exact=True).click()
                        page.evaluate("scrollTo(0, 0)")
                        assert_programme_layout(page, panel, design, width, kind)
                        panel.get_by_role("button", name=f"Create {kind}", exact=True).click()
                        expect(dialog.get_by_role("heading", name=f"Create {kind}")).to_be_visible()
                        # A modal dialog makes the background inert until it closes.
                        expect(nav).to_be_in_viewport()
                        dialog.get_by_role("button", name="Close", exact=True).click()
                        page.evaluate("scrollTo(0, 0)")
                        assert_programme_layout(page, panel, design, width, kind)

                panel.get_by_role("searchbox", name="Search").fill("PAC9001")
                panel.get_by_role("row").filter(has_text="Pacific gateway").get_by_role("button", name="Inspect").click()
                expect(dialog.get_by_text("PAC9004", exact=True)).to_be_visible()
                dialog.get_by_role("button", name="Close", exact=True).click()
                page.evaluate("scrollTo(0, 0)")
                assert_programme_layout(page, panel, design, 390, "rotation")

                nav.get_by_role("link", name="Pagani Air Cargo home").click()
                expect(page.locator("#view-home")).to_be_visible()
                nav.locator("#navToggle").click()
                nav.locator("#mgmtDisclosure").click()
                nav.get_by_role("button", name="Staff", exact=True).click()
                open_staff_page(page, "programmes")
                page.evaluate("scrollTo(0, 0)")
                assert_programme_layout(page, panel, design, 390, "rotation")
                toggle = page.get_by_role("button", name="Staff navigation")
                for expanded in (True, False):
                    if toggle.get_attribute("aria-expanded") != str(expanded).lower():
                        toggle.click()
                    expect(toggle).to_have_attribute("aria-expanded", str(expanded).lower())
                    assert_programme_layout(page, panel, design, 390, "rotation")


def exercise(app):
    import auth
    server=make_server('127.0.0.1',0,app.app,threaded=True); thread=Thread(target=server.serve_forever,daemon=True); thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            setup_context=browser.new_context(base_url=base)
            assert setup_context.request.post('/api/auth/setup',data={'password':'Programme-Staff-123'}).ok
            setup_context.close()
            browser.close()
        with app.db() as con, con:
            con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0097','Programme browser pilot','Active')")
        auth._set_password('PAC0097','Browser-Pilot-123')
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            check_programme_navigation(browser, base)
            staff=browser.new_context(base_url=base,viewport={'width':1365,'height':950})
            staff.route('**/*',lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert staff.request.post('/api/auth/login',data={'pilot_id':'PAC0001','password':'Programme-Staff-123'}).ok
            page=staff.new_page(); errors=[]; page.on('pageerror',lambda error:errors.append(error.stack or str(error)))
            page.goto('/#staff'); page.locator('#consentOk').click(); open_staff_page(page, "programmes")
            pane=page.locator('#staffBody'); expect(pane.get_by_role('heading',name='Tours & Rotations')).to_be_visible()
            dest=os.environ.get('PAC_PROGRAMME_SCREENSHOTS')
            if dest:
                Path(dest).mkdir(parents=True,exist_ok=True); page.screenshot(path=str(Path(dest)/'tours-rotations-desktop.png'),full_page=True)
            pane.get_by_role('button', name='Create tour', exact=True).click()
            tour = pane.locator('dialog')
            tour.get_by_label('Programme ID').fill('UITOUR')
            tour.get_by_label('Mission number series').fill('8100')
            tour.get_by_label('Name', exact=True).fill('Browser navigation tour')
            tour.get_by_label('Description', exact=True).fill('Synthetic tour draft for navigation regression coverage.')
            tour.locator('[name=types]').fill('B738F')
            tour.get_by_role('button', name='Save draft').click()
            expect(pane.get_by_role('row').filter(has_text='UITOUR')).to_contain_text('draft')
            page.evaluate('scrollTo(0, 0)')
            assert_programme_layout(page, page.locator('.programme-management'), 'loadsheet', 1365, 'tour')
            pane.get_by_role('tab',name='Legacy Rotations').click()
            pane.get_by_role('button',name='Create rotation').click()
            form=page.locator('dialog form'); form.locator('[name=id]').fill('UIR1'); expect(form.locator('[name=series]')).to_have_value('8000')
            form.locator('[name=name]').fill('Browser freight loop'); form.locator('[name=description]').fill('Three sector managed rotation.')
            form.locator('[name=bonus]').fill('300'); form.locator('[name=types]').fill('B738F')
            stops=form.locator('[name=airportStop]'); stops.nth(0).fill('KCVG'); stops.nth(1).fill('KMIA'); stops.nth(2).fill('KJFK')
            form.get_by_role('button',name='Add stop').click(); stops=form.locator('[name=airportStop]'); stops.nth(3).fill('KCVG')
            form.locator('[name=cargo]').fill('Inbound mail\nSouthbound freight\nReturns to Cincinnati')
            # Reorder the second and third sectors, preserving an explicit route.
            form.locator('[data-down="1"]').click()
            form.get_by_role('button',name='Refresh preview').click()
            expect(form.locator('[data-preview]')).to_contain_text('PAC8001')
            expect(form.locator('[data-preview]')).to_contain_text('nm')
            form.get_by_role('button',name='Save draft').click()
            search = pane.get_by_role('searchbox',name='Search')
            search.fill('UIR1')
            expect(pane.get_by_role('row').filter(has_text='UIR1')).to_be_visible()
            page.evaluate('scrollTo(0, 0)')
            assert_programme_layout(page, page.locator('.programme-management'), 'loadsheet', 1365, 'rotation')
            pane.get_by_role('button',name='Edit / preview').last.click()
            form=page.locator('dialog form'); form.get_by_role('button',name='Publish').click()
            search.fill('UIR1')
            expect(pane.get_by_role('row').filter(has_text='UIR1').get_by_text('published',exact=True)).to_be_visible()
            pilot=browser.new_context(base_url=base,viewport={'width':390,'height':844})
            pilot.route('**/*',lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert pilot.request.post('/api/auth/login',data={'pilot_id':'PAC0097','password':'Browser-Pilot-123'}).ok
            assert pilot.request.get('/api/staff/programmes').status==403
            boot=pilot.request.get('/api/bootstrap').json(); assert any(r['id']=='UIR1' for r in boot['rotations'])
            page.set_viewport_size({'width':390,'height':844}); assert pane.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if dest: page.screenshot(path=str(Path(dest)/'tours-rotations-mobile.png'),full_page=True)
            pane.get_by_role('button',name='Edit / preview').last.click(); form=page.locator('dialog form'); form.get_by_role('button',name='Retire').click()
            search.fill('UIR1')
            expect(pane.get_by_role('row').filter(has_text='UIR1').get_by_text('retired',exact=True)).to_be_visible()
            assert pilot.request.post('/api/booking',data={'mission_id':'PAC8001','aircraft':'B738F'}).status in (400,409)
            assert not any(r['id']=='UIR1' for r in pilot.request.get('/api/bootstrap').json()['rotations'])
            assert not [e for e in errors if '09c-programmes.js' in e], errors
            browser.close()
    finally:
        server.shutdown(); thread.join()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data,PAC_STAGING='1')
        shutil.copy2(ROOT/'data/runways.json',data)
        import app
        exercise(app)
    print('ok Chromium staff workflow, publication, pilot authorization, retirement, desktop and mobile layout')
