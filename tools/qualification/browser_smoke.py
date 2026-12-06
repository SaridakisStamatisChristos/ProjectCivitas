"""Exercise the actual packaged workstation in Chromium, not an HTTP mock."""
import argparse
import json
import tempfile
import threading
from pathlib import Path
from civitas.workstation import JobStore, LocalServer
from playwright.sync_api import sync_playwright, expect
from importlib.metadata import version

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    root=p.parse_args().output.resolve()
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as d, JobStore(Path(d)/"jobs") as store:
        with LocalServer(store) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch()
                    page=browser.new_page(viewport={"width":1500,"height":1000},accept_downloads=True)
                    errors=[];offsite=[]
                    page.on("pageerror",lambda e: errors.append(str(e)))
                    page.on("request",lambda r:offsite.append(r.url) if not (r.url.startswith(server.origin+"/") or r.url.startswith("blob:")) else None)
                    page.goto(server.origin)
                    expect(page.locator("#message")).to_have_text("Template loaded")
                    c=json.loads(page.locator("#scenario").input_value())
                    c.update(name="Browser baseline",population=100,steps=4)
                    page.locator("#scenario").fill(json.dumps(c,indent=2))
                    page.locator("#validate").click()
                    expect(page.locator("#message")).to_have_text("Scenario valid")
                    page.locator("#create").click()
                    expect(page.locator("#status")).to_contain_text("complete · 4/4 periods",timeout=30000)
                    first=page.locator("#job").input_value()
                    page.locator("#inspect").click()
                    expect(page.locator("#details")).to_be_visible()
                    c.update(name="Browser alternative",tax_rate=.1)
                    page.locator("#scenario").fill(json.dumps(c,indent=2))
                    page.locator("#create").click()
                    page.wait_for_function("old => document.getElementById('job').value !== old",arg=first)
                    expect(page.locator("#status")).to_contain_text("complete · 4/4 periods",timeout=30000)
                    second=page.locator("#job").input_value()
                    assert first!=second
                    page.locator("#other").select_option(first)
                    page.locator("#render").click()
                    expect(page.locator("#plot")).to_be_visible(timeout=20000)
                    page.wait_for_function("document.getElementById('plot').naturalWidth > 0")
                    with page.expect_download() as dl:page.locator("#csv").click()
                    dl.value.save_as(root/"comparison.csv")
                    page.locator("#societyTemplate").click()
                    expect(page.locator("#message")).to_have_text("Society template loaded")
                    society=json.loads(page.locator("#scenario").input_value());society["steps"]=5
                    page.locator("#scenario").fill(json.dumps(society))
                    page.locator("#validate").click();expect(page.locator("#message")).to_have_text("Scenario valid")
                    page.locator("#create").click()
                    page.wait_for_function("old => document.getElementById('job').value !== old",arg=second)
                    expect(page.locator("#status")).to_contain_text("complete · 5/5 periods",timeout=60000)
                    page.locator("#societyInspect").click();expect(page.locator("#details")).to_contain_text("timeline")
                    page.locator("#societyNetwork").click();expect(page.locator("#plot")).to_be_visible(timeout=20000)
                    page.wait_for_function("document.getElementById('plot').naturalWidth > 0")
                    with page.expect_download() as dl:page.locator("#societyExport").click()
                    dl.value.save_as(root/"society.json")
                    observed=json.loads((root/"society.json").read_text(encoding="utf-8"))
                    assert observed["observed_through"]==5 and observed["timeline"] and observed["closing_network"]["edges"]
                    page.screenshot(path=root/"workstation.png",full_page=True)
                    assert not errors,errors
                    assert not offsite,offsite
                    report={"status":"PASS","version":version("civitas-sim"),"chromium":browser.version,"jobs":3,"periods":13,
                        "external_requests":offsite,"errors":errors,"csv_bytes":(root/"comparison.csv").stat().st_size}
                    (root/"browser.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                    print(report)
                    browser.close()
            finally:server.shutdown();t.join()

if __name__=="__main__":
    main()
