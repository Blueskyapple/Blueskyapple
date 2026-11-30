"""Compare two CSV merger HTML files. Requires Python, Playwright and Chromium."""
import argparse
import csv
from pathlib import Path
from shutil import which
from statistics import median
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright


def fixtures(folder, paragraphs):
    paths = [folder / "january.csv", folder / "february.csv"]
    expected = folder / "expected.csv"
    note = ("The maintenance team inspected the west entrance, recorded the measurements "
            "and sent the report to the building manager. " * paragraphs)
    with expected.open("w", newline="", encoding="utf-8-sig") as merged:
        output = csv.writer(merged)
        output.writerow(["id", "note"])
        for month, path in enumerate(paths):
            with path.open("w", newline="", encoding="utf-8") as source:
                writer = csv.writer(source)
                writer.writerow(["note", "id"] if month else ["id", "note"])
                for row in range(2048):
                    number = f"{2048 * month + row:06}"
                    text = f"{note}Record {number}."
                    if row % 8 == 0:
                        text += '\nStatus: "closed".'
                    output.writerow([number, text])
                    writer.writerow([text, number] if month else [number, text])
    return paths, expected.read_bytes()


def measure(browser, html, paths, expected):
    page = browser.new_page()
    try:
        page.context.set_offline(True)
        page.set_content(html.read_text(encoding="utf-8"))
        page.evaluate("""() => {
          const ready = document.querySelector('#ready');
          window.elapsed = new Promise(resolve => {
            document.querySelector('#files').addEventListener('change', () => {
              const start = performance.now();
              const observer = new MutationObserver(() => {
                if (!ready.hidden) {
                  observer.disconnect();
                  resolve(performance.now() - start);
                }
              });
              observer.observe(ready, {attributes: true, attributeFilter: ['hidden']});
            }, {capture: true, once: true});
          });
        }""")
        page.locator("#files").set_input_files(paths)
        page.locator("#save").wait_for()
        elapsed = page.evaluate("window.elapsed")
        with page.expect_download() as item:
            page.locator("#save").click()
        if item.value.path().read_bytes() != expected:
            raise ValueError(f"Incorrect output from {html}")
        return elapsed
    finally:
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--runs", type=int, default=7)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with TemporaryDirectory() as tmp, sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=which("chromium"))
        print("Chromium", browser.version, flush=True)
        for name, paragraphs in [("long notes", 20), ("short notes", 0)]:
            paths, expected = fixtures(Path(tmp), paragraphs)
            samples = [[], []]
            for run in range(args.runs + 1):
                for i in ([0, 1] if run % 2 == 0 else [1, 0]):
                    elapsed = measure(browser, [args.baseline, args.candidate][i], paths, expected)
                    if run:
                        samples[i].append(elapsed)
            before, after = map(median, samples)
            print(f"{name}, {sum(p.stat().st_size for p in paths):,} input bytes")
            print(f"  baseline ms: {samples[0]}\n  candidate ms: {samples[1]}")
            print(f"  medians: {before:.1f} / {after:.1f} ms = {before / after:.2f}x", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
