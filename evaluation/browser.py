"""Optional local browser probe for a synthetic, isolated installation."""

import argparse
from pathlib import Path
from urllib.parse import urlsplit


def outcome(issues, manual, blocked):
    return 1 if issues else 2 if manual or blocked else 0


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser()
    parser.add_argument("axe", type=Path, help="Freigegebene lokale axe.min.js")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    source = args.axe.read_text(encoding="utf-8")
    origin = f"http://127.0.0.1:{args.port}"
    blocked, issues, manual = [], [], []

    def route(request_route):
        url = urlsplit(request_route.request.url)
        if url.scheme == "http" and url.netloc == f"127.0.0.1:{args.port}":
            request_route.continue_()
        else:
            blocked.append(url.scheme)
            request_route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(service_workers="block")
        context.route("**/*", route)
        page = context.new_page()
        page.goto(origin + "/ui/login")
        for stage in ("Anmeldung", "Tagesansicht", "Vorschau", "Abbruch", "Fehlermeldung"):
            input(f"{stage} mit synthetischen Daten anzeigen. Erst dann Eingabetaste drücken. ")
            if not page.url.startswith(origin + "/"):
                raise RuntimeError("Unerwarteter Ursprung")
            for width in (1280, 360):
                page.set_viewport_size({"width": width, "height": 800})
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                if not page.evaluate("() => !!window.axe"):
                    page.evaluate(source)
                report = page.evaluate("""async () => {
                    const result = await axe.run(document, {runOnly: {type: 'tag',
                       values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}});
                    return [result.violations.map(v => v.id), result.incomplete.map(v => v.id),
                            result.passes.length, axe.version];
                }""")
                fails, review, passed, version = report
                if not (fails or review or passed):
                    raise RuntimeError("Keine auswertbaren Regeln")
                print(stage, width, version, "Befunde", fails, "Nachprüfen", review)
                issues.extend(fails)
                manual.extend(review)
        browser.close()
    print("Blockierte Anforderungen", len(blocked), "Befunde", len(issues), "Offene Prüfungen", len(manual))
    return outcome(issues, manual, blocked)


if __name__ == "__main__":
    raise SystemExit(main())
