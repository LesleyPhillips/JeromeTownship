import os
import requests
from time import sleep
from bs4 import BeautifulSoup
import re


BASE_URL = "https://www.jerometownship.com/home/showpublisheddocument/"
OUTPUT_DIR = r"E:\JeromeTownship"

START = 1562
END = 5346

#COOKIE_STRING = """ASP.NET_SessionId=jtl1ovvupuqqaloom3flykaa; __RequestVerificationToken=4xn0gBX2sq84q3hhEAHI1DyTyMhMWXHivDswe31Y6dgOCfUGyC5W3Z9ranrUz-FqhIhS_hy7ZfStMaiaxW82N013UduNoR_Dz3uaYVgKVKQ1; BIGipServer~AUTO-VISION~visionlive~www.jerometownship.com_443=!yzc7TKnf8yPGLNhVP4iwlHrxKtkxx6tkAdRSBKeou8e9snWW8cvUK80/oCQ1LK9twwtPpYp/GokPtQ==; RT="z=1&dm=www.jerometownship.com&si=58566a3b-d9fa-4bc3-8472-5cde4a970e25&ss=mmuzbnfi&sl=1&tt=6l&rl=1&nu=mra63z7&cl=53f"; TS01af151e=0106cf681b489d2e6799bc03e93d72578b0fa379cc0aa4065ce81ad52637d0dd09c21e948b606c96c803495b3569d613df0c41d423f48cb2c79c7048354c9340e1e3b56fdbd95cddea92509c34ee9c6455c7271bab8c54fc8648c1ce284d741c2d3c24a3fe021253cfdce7b7dc42687eca8bb95c24;"""
#"cookie": COOKIE_STRING,
   
HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "accept-encoding": "gzip, deflate, br, zstd",
    "accept-language": "en-US,en;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "priority": "u=0, i",
    "sec-ch-ua": "\"Not:A-Brand\";v=\"99\", \"Google Chrome\";v=\"145\", \"Chromium\";v=\"145\"",
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": "\"Windows\"",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
}

session = requests.Session()
session.headers.update(HEADERS)
#session.get("https://www.jerometownship.com", timeout=20)
session.get((f"{BASE_URL}{START}"), timeout=20, allow_redirects=True)
print(session.cookies.get_dict())

def get_real_pdf_url(doc_number):
    url = f"{BASE_URL}{doc_number}"
    r = session.get(url, timeout=20)

    if r.status_code != 200:
        return None

    html = r.text
    soup = BeautifulSoup(html, "html.parser")

    # 1. Try iframe
    iframe = soup.find("iframe")
    if iframe and iframe.get("src"):
        src = iframe["src"]
        if not src.startswith("http"):
            src = "https://www.jerometownship.com" + src
        return src

    # 2. Try direct <a>
    link = soup.find("a", href=True)
    if link and "showpublisheddocument" in link["href"]:
        src = link["href"]
        if not src.startswith("http"):
            src = "https://www.jerometownship.com" + src
        return src

    # 3. Try regex for versioned URL
    m = re.search(r'/home/showpublisheddocument/\d+/\d+', html)
    if m:
        return "https://www.jerometownship.com" + m.group(0)

    # 4. Try requesting the wrapper page as a PDF viewer
    pdf_headers = session.headers.copy()
    pdf_headers["Accept"] = "application/pdf"

    r2 = session.get(url, headers=pdf_headers, timeout=20, allow_redirects=True)

    # If redirected to a versioned URL, use it
    if r2.url != url and "/home/showpublisheddocument/" in r2.url:
        return r2.url

    # If the content type is PDF, then this IS the file
    if "application/pdf" in r2.headers.get("Content-Type", "").lower():
        return url

    # Only print MISS if *all* methods fail
    print(f"[MISS] No valid file source found for {doc_number}")
    return None

def download_file(doc_number):
    real_url = get_real_pdf_url(doc_number)
    if not real_url:
        return

    print(f"Downloading {doc_number} from {real_url}...")

    r = session.get(real_url, timeout=20, allow_redirects=True)

    if r.status_code != 200:
        print(f"[MISS] {doc_number} returned {r.status_code}")
        return

    content_type = r.headers.get("Content-Type", "").lower()

    # Determine file extension
    if "pdf" in content_type:
        ext = ".pdf"
    elif "word" in content_type or "msword" in content_type:
        ext = ".doc"
    elif "officedocument.wordprocessingml.document" in content_type:
        ext = ".docx"
    elif "excel" in content_type:
        ext = ".xls"
    elif "spreadsheetml" in content_type:
        ext = ".xlsx"
    else:
        # fallback
        ext = ".bin"

    output_path = os.path.join(OUTPUT_DIR, f"{doc_number}{ext}")

    with open(output_path, "wb") as f:
        f.write(r.content)

    print(f"[OK] Saved {doc_number}{ext}")


def main():
    print(f"Downloading documents {START} through {END}...")
#    download_file(1562) # word doc

    for doc_number in range(START, END + 1):
        download_file(doc_number)
        sleep(0.2)

if __name__ == "__main__":
    main()
