"""Optional Chromium smoke test against a running local test server with OSRA."""
from pathlib import Path
import argparse
import shutil

from playwright.sync_api import expect, sync_playwright

SAMPLES = Path(__file__).parent / "osra_samples"


def exercise(page):
    errors = []
    posts = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: posts.append(req.url.split("/api/")[-1]) if req.method == "POST" else None)
    page.set_default_timeout(25000)
    q = page.locator
    route, insert = q("#route"), q("#osra-insert")
    route.fill("原料 → 产物")
    route.evaluate("(r) => r.setSelectionRange(3, 3)")
    q("#osra-open").click()
    q("#osra-file").set_input_files(SAMPLES / "benzene.png")
    expect(insert).to_be_enabled()
    expect(q("#osra-smiles")).to_have_value("c1ccccc1")
    expect(route).to_have_value("原料 → 产物")
    # A cropped region must invalidate the earlier approval immediately.
    rect = q("#osra-source").bounding_box()
    mouse = page.mouse
    mouse.move(rect["x"] + 2, rect["y"] + 2)
    mouse.down()
    mouse.move(rect["x"] + rect["width"] - 2, rect["y"] + rect["height"] - 2, steps=6)
    mouse.up()
    expect(q("#osra-reset")).to_be_visible()
    expect(insert).to_be_enabled()
    q("#osra-smiles").fill("CC.O")
    expect(insert).to_be_disabled()
    expect(q("#osra-status")).to_contain_text("多个结构")
    q("#osra-smiles").fill("OC(=O)C")
    expect(insert).to_be_enabled()
    insert.click()
    expect(route).to_have_value("原料 CC(=O)O → 产物")
    expect(q("#smiles-preview-code")).to_have_text("CC(=O)O")
    expect(q("#smiles-preview")).to_be_visible()
    print("upload / crop / retry / validate / insert at cursor / preview OK", flush=True)
    # Image paste should not overwrite a highlighted route, even on cancellation.
    route.select_text()
    page.evaluate("""async () => {
      const canvas = document.createElement('canvas');
      canvas.width=320; canvas.height=150;
      const ctx=canvas.getContext('2d');
      ctx.fillStyle='white'; ctx.fillRect(0,0,320,150);
      const blob=await new Promise(r=>canvas.toBlob(r));
      const clip=new DataTransfer();
      clip.items.add(new File([blob],'blank.png',{type:'image/png'}));
      document.getElementById('route').dispatchEvent(new ClipboardEvent('paste',
        {clipboardData:clip, bubbles:true, cancelable:true}));
    }""")
    expect(q("#osra-status")).to_contain_text("线条")
    expect(q("#osra-source")).to_be_visible()
    expect(insert).to_be_disabled()
    # Direct edits in the visible frame are validated without a return dialog.
    editor = q("#osra-drawing")
    expect(editor).to_be_visible()
    page.wait_for_function("() => !!document.querySelector('#osra-drawing').contentWindow.jsmeApplet")
    editor.evaluate("f => f.contentWindow.loadNitrobenzene()")
    expect(insert).to_be_enabled()
    expect(q("#osra-status")).to_contain_text("带电")
    expect(route).to_have_value("原料 CC(=O)O → 产物")
    page.keyboard.press("Escape")
    expect(q("#osra")).not_to_be_visible()
    expect(route).to_have_value("原料 CC(=O)O → 产物")
    print("paste / failure / original retained / draw / cancel OK", flush=True)
    route.select_text()
    q("#osra-open").click()
    # A real two-molecule image must request cropping before committing anything.
    q("#osra-file").set_input_files(SAMPLES / "two.png")
    expect(q("#osra-status")).to_contain_text("框选")
    expect(insert).to_be_disabled()
    rect = q("#osra-source").bounding_box()
    mouse.move(rect["x"] + 1, rect["y"] + 1)
    mouse.down()
    mouse.move(rect["x"] + rect["width"] * .5, rect["y"] + rect["height"] - 1, steps=5)
    mouse.up()
    expect(insert).to_be_enabled()
    expect(q("#osra-smiles")).to_have_value("c1ccccc1")
    q("#osra-next").click()
    expect(insert).to_be_disabled()
    expect(q("#osra-chain figure")).to_have_count(1)
    expect(route).to_have_value("原料 CC(=O)O → 产物")
    rect = q("#osra-source").bounding_box()
    mouse.move(rect["x"] + rect["width"] * .505, rect["y"] + 1)
    mouse.down()
    mouse.move(rect["x"] + rect["width"] - 1, rect["y"] + rect["height"] - 1, steps=5)
    mouse.up()
    expect(insert).to_be_enabled()
    expect(q("#osra-smiles")).to_have_value("O=C(O)c1ccccc1")
    insert.click()
    expect(route).to_have_value("原料 CC(=O)O → 产物 c1ccccc1→O=C(O)c1ccccc1")
    q("#route-arrow").click()
    q("#route-arrow").click()
    expect(route).to_have_value("原料 CC(=O)O → 产物 c1ccccc1→O=C(O)c1ccccc1→")
    route.fill("原料 CC(=O)O → 产物")
    route.select_text()
    q("#osra-open").click()
    print("two crops / route order / arrow button OK", flush=True)
    q("#osra-file").set_input_files(SAMPLES / "aspirin.png")
    expect(q("#osra-source")).to_be_visible()
    q("#osra-smiles").fill("C1CCCCC1")
    expect(insert).to_be_enabled()
    page.wait_for_timeout(1200)
    expect(q("#osra-smiles")).to_have_value("C1CCCCC1")
    route.evaluate("(r) => r.select()")
    insert.click()
    expect(route).to_have_value("原料 CC(=O)O → 产物 C1CCCCC1")
    page.set_viewport_size({"width": 390, "height": 844})
    q("#osra-open").click()
    q("#osra-file").set_input_files(SAMPLES / "benzene.png")
    expect(insert).to_be_enabled()
    assert q("#osra").evaluate("d => d.scrollWidth <= d.clientWidth")
    q("#osra-close").click()
    expect(q("#osra")).not_to_be_visible()
    assert not errors, errors
    assert posts and set(posts) <= {"mechanism/image-to-structure", "mechanism/structure-preview"}, posts
    print("stale response / selection preserved / narrow screen / no automatic design OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        try:
            tab = browser.new_page(viewport={"width": 1280, "height": 900})
            tab.goto(f"http://127.0.0.1:{args.port}/mechanism-match")
            exercise(tab)
        finally:
            browser.close()
