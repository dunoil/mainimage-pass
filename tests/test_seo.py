"""SEO surface tests: guide, robots, sitemap, meta, structured data."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("CREEM_API_KEY", "test_stub_key")
os.environ.setdefault("CREEM_DEV_STUB", "1")

import app as app_module  # noqa: E402

client = app_module.app.test_client()
passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name)


GUIDE = "/guides/amazon-listing-suppressed-main-image"
home = client.get("/").get_data(as_text=True)
audit = client.get("/audit").get_data(as_text=True)
guide_resp = client.get(GUIDE)
guide = guide_resp.get_data(as_text=True)
robots = client.get("/robots.txt")
sitemap = client.get("/sitemap.xml")

check("guide route 200", guide_resp.status_code == 200)
check("robots 200", robots.status_code == 200)
check("sitemap 200", sitemap.status_code == 200)
check("robots points to sitemap",
      "Sitemap: https://mainimagepass.site/sitemap.xml"
      in robots.get_data(as_text=True))
sm = sitemap.get_data(as_text=True)
for path in ["/", "/audit", GUIDE, "/privacy", "/terms"]:
    check("sitemap has " + path,
          ("https://mainimagepass.site" + path) in sm)
check("home canonical", 'rel="canonical" href="https://mainimagepass.site/"' in home)
check("audit canonical",
      'rel="canonical" href="https://mainimagepass.site/audit"' in audit)
check("guide canonical",
      'rel="canonical" href="https://mainimagepass.site' + GUIDE + '"' in guide)
for name, page in [("home", home), ("audit", audit), ("guide", guide)]:
    check(name + " has title", "<title>" in page)
    check(name + " has meta description", 'name="description"' in page)
    check(name + " og image absolute",
          "https://mainimagepass.site/static/og-image.png" in page)
    check(name + " twitter card", 'name="twitter:card"' in page)
    check(name + " no em or en dash", "—" not in page and "–" not in page)
    check(name + " no old prices", "$3 " not in page and "$9" not in page
          and "$5 " not in page and "$13" not in page and "$26" not in page)
    check(name + " no old checkout links",
          "prod_37mpZte9khnqN9OLYn7ju1" not in page
          and "prod_RXbnkah3KLP0kpIsXqmFL" not in page
          and "prod_6606Plr36yLgdYkkv5ISjP" not in page)

# Structured data parses and is truthful
blocks = re.findall(r'application/ld\+json">\s*(\{.*?\})\s*</script>',
                    home, re.S)
check("home has 2 JSON-LD blocks", len(blocks) == 2)
parsed = []
for b in blocks:
    try:
        parsed.append(json.loads(b))
    except Exception:
        parsed.append(None)
check("JSON-LD parses", all(parsed))
app_ld = [p for p in parsed if p and p.get("@type") == "WebApplication"]
check("WebApplication present", len(app_ld) == 1)
offers = app_ld[0]["offers"] if app_ld else []
check("offers free and 4.99",
      sorted(o["price"] for o in offers) == ["0", "4.99"])
check("no fake ratings", "aggregateRating" not in home
      and "review" not in home.lower().split("ld+json")[1].split("</script>")[0])
faq = [p for p in parsed if p and p.get("@type") == "FAQPage"]
check("FAQPage present", len(faq) == 1)
if faq:
    for q in faq[0]["mainEntity"]:
        check("FAQ visible: " + q["name"][:40], q["name"] in home)

guide_blocks = re.findall(r'application/ld\+json">\s*(\{.*?\})\s*</script>',
                          guide, re.S)
check("guide JSON-LD parses",
      len(guide_blocks) == 1 and bool(json.loads(guide_blocks[0])))

# Guide content and internal links
for needle in ["RGB(255,255,255)", "85%", "247", "5 fixes",
               "$4.99", 'href="/#tool"', 'href="/audit"']:
    check("guide contains " + needle, needle in guide)
check("home links to guide", GUIDE in home)
check("audit links to guide", GUIDE in audit)
check("guide readable without JS", "<script" not in guide.split("ld+json")[1].split("</script>", 1)[1])

print("== %d passed, %d failed ==" % (passed, failed))
sys.exit(1 if failed else 0)
