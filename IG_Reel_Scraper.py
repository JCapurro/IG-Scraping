from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime as dt
from typing import Any, Dict, List, Optional, Set, Tuple

# Mantener compatibilidad: usar el mismo sessionid del script original si no se provee otro
DEFAULT_SESSIONID = (
    "633598290%3AT4KGeTBptXAp0r%3A18%3AAYdwQEdZ37gAY1q2I2xUx1PzJLtkjplmMPoKZ3HyNKDx"
)

import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


def create_chrome_driver() -> webdriver.Chrome:
    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-infobars")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    options.add_argument(f"--user-agent={user_agent}")
    driver = webdriver.Chrome(options=options)
    return driver


def add_session_cookie(driver: webdriver.Chrome, sessionid: str) -> None:
    # Replica EXACTA del script original
    driver.get("https://www.instagram.com/")
    time.sleep(5)
    cookie = {
        "name": "sessionid",
            "value": sessionid,
        "domain": ".instagram.com",
            "path": "/",
    }
    driver.add_cookie(cookie)
    driver.refresh()
    time.sleep(5)


def wait_random(min_seconds: float, max_seconds: float) -> None:
    time.sleep(random.uniform(min_seconds, max_seconds))


def extract_reel_id_from_url(url: str) -> str:
    match = re.search(r"/reel/([^/?#]+)/?", url)
    return match.group(1) if match else ""


def extract_text_or_empty(driver: webdriver.Chrome, by: By, selector: str) -> str:
    try:
        return driver.find_element(by, selector).text.strip()
    except Exception:
        return ""


def parse_int_from_text(text: str) -> Optional[int]:
    if not text:
        return None
    # Handle formats like 12.3K, 4.5M, 1,234
    text = text.replace(",", "").strip().lower()
    multiplier = 1
    if text.endswith("k"):
        multiplier = 1_000
        text = text[:-1]
    elif text.endswith("m"):
        multiplier = 1_000_000
        text = text[:-1]
    try:
        return int(float(text) * multiplier)
    except Exception:
        return None


def try_extract_json_ld_stats(driver: webdriver.Chrome) -> Tuple[Optional[int], Optional[int]]:
    # Attempt to parse likes/views from JSON-LD blocks if present
    try:
        scripts = driver.find_elements(By.CSS_SELECTOR, 'script[type="application/ld+json"]')
        for s in scripts:
            try:
                data = json.loads(s.get_attribute("innerText"))
            except Exception:
                continue
            # Normalize to list
            blocks = data if isinstance(data, list) else [data]
            for b in blocks:
                interaction = b.get("interactionStatistic")
                if not interaction:
                    continue
                interactions = interaction if isinstance(interaction, list) else [interaction]
                likes = None
                views = None
                for it in interactions:
                    it_type = it.get("interactionType", {}).get("@type") or it.get("name")
                    count = it.get("userInteractionCount")
                    if not isinstance(count, (int, float)):
                        continue
                    if it_type in ("LikeAction", "like"):
                        likes = int(count)
                    if it_type in ("WatchAction", "view"):
                        views = int(count)
                if likes is not None or views is not None:
                    return likes, views
    except Exception:
        pass
    return None, None


def navigate_to_profile_reels_tab(driver: webdriver.Chrome, profile_url: str, min_delay: float, max_delay: float) -> None:
    # Mantenido por compatibilidad, pero ya no se usa: ahora vamos directo a /reels/
    reels_url = profile_url.rstrip('/') + '/reels/'
    driver.get(reels_url)
    wait_random(min_delay, max_delay)


def collect_profile_reel_links(
    driver: webdriver.Chrome,
    profile_url: str,
    max_reels: int,
    min_delay: float,
    max_delay: float,
    max_scroll_attempts: int = 60,
) -> List[str]:
    # Ir directo a /reels/ y hacer scroll para cargar más tiles
    reels_url = profile_url.rstrip('/') + '/reels/'
    driver.get(reels_url)
    wait_random(min_delay, max_delay)

    links: List[str] = []
    seen: Set[str] = set()

    # Detección inicial: si no hay ningún enlace a reels, retornar vacío sin scrollear
    initial_anchors = driver.find_elements(By.CSS_SELECTOR, "a[href*='/reel/']")
    if not initial_anchors:
        return []

    # Si hay reels, recién ahí habilitamos el scroll progresivo
    scroll_attempts = 0
    last_count = 0

    while len(links) < max_reels and scroll_attempts < max_scroll_attempts:
        anchors = driver.find_elements(By.CSS_SELECTOR, "a[href*='/reel/']")
        for a in anchors:
            try:
                href = a.get_attribute("href")
                if not href or "/reel/" not in href:
                    continue
                url = href.split("?", 1)[0]
                if url in seen:
                    continue
                seen.add(url)
                links.append(url)
                if len(links) >= max_reels:
                    break
            except Exception:
                continue

        if len(links) == last_count:
            scroll_attempts += 1
        else:
            scroll_attempts = 0
        last_count = len(links)

        try:
            driver.find_element(By.TAG_NAME, "body").send_keys(Keys.END)
        except Exception:
            pass
        wait_random(min_delay, max_delay)

    return links


def parse_artist_and_song(audio_text: str) -> Tuple[Optional[str], Optional[str]]:
    if not audio_text:
        return None, None
    text = audio_text.strip()
    # Intento común: "Artista - Canción"
    if "-" in text:
        parts = text.split(" - ", 1)
        return parts[0].strip() or None, parts[1].strip() or None
    # A veces usan separador medio punto
    if "·" in text:
        parts = text.split(" · ", 1)
        # Orden no siempre consistente; dejamos como (artista, canción) si parece adecuado
        return parts[0].strip() or None, parts[1].strip() or None
    if "•" in text:
        parts = text.split("•", 1)
        return parts[0].strip() or None, parts[1].strip() or None
    # Si el texto trae "Original audio" lo tratamos como original
    if "original" in text.lower():
        return None, None
    # Fallback: solo canción
    return None, text


def extract_audio_from_reel(driver: webdriver.Chrome, min_delay: float, max_delay: float) -> Optional[Tuple[str, Optional[str], Optional[str]]]:
    # Devuelve (audio_id, artista, cancion) o None si es original o no se encuentra
    wait_random(min_delay, max_delay)
    try:
        audio_anchor = driver.find_element(By.CSS_SELECTOR, 'a[href*="/audio/"]')
    except Exception:
        try:
            audio_anchor = driver.find_element(By.XPATH, "//a[contains(@href,'/audio/')]")
        except Exception:
            return None

    audio_href = audio_anchor.get_attribute("href") or ""
    m = re.search(r"/audio/(\d+)", audio_href)
    if not m:
        return None
    audio_id = m.group(1)

    audio_text = (audio_anchor.text or '').strip()
    # Si es audio original, ignorar
    if 'original' in audio_text.lower():
        return None
    artist, song = parse_artist_and_song(audio_text)
    return audio_id, artist, song


def collect_reel_links(
    driver: webdriver.Chrome,
    audio_url: str,
    max_reels: int,
    min_delay: float,
    max_delay: float,
    max_scroll_attempts: int = 40,
) -> List[str]:
    driver.get(audio_url)
    wait_random(3, 4)

    post_links: Set[str] = set()
    scroll_attempts = 0
    last_count = 0

    while len(post_links) < max_reels and scroll_attempts < max_scroll_attempts:
        try:
            driver.find_element(By.TAG_NAME, "body").send_keys(Keys.END)
        except Exception:
            pass
        wait_random(min_delay, max_delay)

        anchors = driver.find_elements(By.CSS_SELECTOR, 'a[href*="/reel/"]')
        for a in anchors:
            try:
                href = a.get_attribute("href")
                if href and "/reel/" in href:
                    post_links.add(href.split("?", 1)[0])
            except Exception:
                continue

    if len(post_links) == last_count:
        scroll_attempts += 1
    else:
        scroll_attempts = 0
    last_count = len(post_links)

    links = list(post_links)[:max_reels]
    print(f"✅ Collected {len(links)} reel links.")
    return links


def scrape_single_reel(
    driver: webdriver.Chrome,
    link: str,
    min_delay: float,
    max_delay: float,

) -> Dict[str, Any]:
    driver.get(link)
    # Wait for time tag or article as a signal the post has loaded
    try:
        WebDriverWait(driver, 8).until(
            EC.presence_of_element_located((By.TAG_NAME, "time"))
        )
    except Exception:
        wait_random(min_delay, max_delay)

    # Username and profile URL
        username = ""
        profile_url = ""
    try:
        # Try common header area first
        header_links = driver.find_elements(By.CSS_SELECTOR, "header a[role='link']")
        for a in header_links:
            href = a.get_attribute("href") or ""
            text = a.text.strip()
            if href.startswith("https://www.instagram.com/") and text:
                username = text
                profile_url = href
                break
    except Exception:
        pass

    # Caption
    caption = ""
    # Try data-testid first
    try:
        caption = driver.find_element(By.XPATH, '//div[@data-testid="post-comment-root"]').text.strip()
    except Exception:
        # fallback: first aria-label paragraph
        try:
            caption = driver.find_element(By.CSS_SELECTOR, "div[role='dialog'] h1, h2, h3").text.strip()
        except Exception:
            caption = ""
            pass

    # Date/Time
    iso_datetime = ""
    try:
        iso_datetime = driver.find_element(By.TAG_NAME, "time").get_attribute("datetime") or ""
    except Exception:
        iso_datetime = ""

    # Audio info from the reel page (if visible)
    audio_name = ""
    audio_id = ""
    try:
        audio_anchor = driver.find_element(By.CSS_SELECTOR, 'a[href*="/audio/"]')
        audio_name = (audio_anchor.text or "").strip()
        audio_href = audio_anchor.get_attribute("href") or ""
        m = re.search(r"/audio/(\d+)", audio_href)
        if m:
            audio_id = m.group(1)
    except Exception:
        pass

    # Comments
    comments: List[str] = []
    try:
        wait_random(min_delay, max_delay)
        comment_elements = driver.find_elements(By.CLASS_NAME, "xt0psk2")
        for elem in comment_elements:
            try:
                span = elem.find_element(By.CLASS_NAME, "_ap3a")
                text = span.text.strip()
                if text:
                    comments.append(text)
            except Exception:
                continue
        if comments:
            # First text block is usually the caption
            comments = comments[1:]
    except Exception:
        comments = []

    # Likes/Views (best-effort)
    likes, views = try_extract_json_ld_stats(driver)
    if likes is None or views is None:
        # heuristic: search visible counters (EN/ES)
        try:
            counters = driver.find_elements(
                By.XPATH,
                "//*[contains(translate(text(),'VEWSLIKREPRODUCCIONESME GUSTA','vewslikreproduccionesme gusta'), 'views') or "
                "contains(translate(text(),'VEWSLIKREPRODUCCIONESME GUSTA','vewslikreproduccionesme gusta'), 'likes') or "
                "contains(translate(text(),'VEWSLIKREPRODUCCIONESME GUSTA','vewslikreproduccionesme gusta'), 'reproducciones') or "
                "contains(translate(text(),'VEWSLIKREPRODUCCIONESME GUSTA','vewslikreproduccionesme gusta'), 'me gusta')]",
            )
            for c in counters:
                text = (c.text or "").strip()
                if not text:
                    continue
                lower = text.lower()
                numbers = re.findall(r"[\d,.]+[kKmM]?", text)
                value = parse_int_from_text(numbers[0]) if numbers else None
                if value is None:
                    continue
                if ("like" in lower or "me gusta" in lower) and likes is None:
                    likes = value
                if ("view" in lower or "reproducciones" in lower) and views is None:
                    views = value
        except Exception:
            pass

    result: Dict[str, Any] = {
        "Reel ID": extract_reel_id_from_url(link),
        "Post URL": link,
        "Username": username,
        "Profile URL": profile_url,
        "Caption": caption,
        "Date/Time": iso_datetime,
        "Audio Name": audio_name,
        "Audio ID": audio_id,
        "Views": views,
        "Likes": likes,
        "Comment Count": len(comments),
        "Comments": comments,
    }
    return result


def parse_date(date_str: Optional[str]) -> Optional[dt]:
    if not date_str:
        return None
    # Accept ISO or YYYY-MM-DD
    try:
        if len(date_str) <= 10:
            return dt.strptime(date_str, "%Y-%m-%d")
        return dt.fromisoformat(date_str)
    except Exception:
        return None


def within_range(iso_datetime: str, start: Optional[dt], end: Optional[dt]) -> bool:
    if not start and not end:
        return True
    try:
        d = dt.fromisoformat(iso_datetime.replace("Z", "+00:00"))
    except Exception:
        return False
    if start and d < start:
        return False
    if end and d > end:
        return False
    return True


def run() -> int:
    parser = argparse.ArgumentParser(description="Scraper de Reels por lista de perfiles (Excel)")
    parser.add_argument("--profiles-xlsx", dest="profiles_xlsx", type=str, required=True, help="Ruta al Excel con columna de URLs de perfiles")
    parser.add_argument("--profiles-col", dest="profiles_col", type=str, default="profile_url", help="Nombre de la columna con URLs de perfiles")
    parser.add_argument("--sessionid", dest="sessionid", type=str, help="Cookie sessionid de Instagram. Si no se indica, se usa INSTA_SESSIONID del entorno o el valor por defecto")
    parser.add_argument("--max-reels", dest="max_reels", type=int, default=200)
    parser.add_argument("--delay-min", dest="delay_min", type=float, default=2.5)
    parser.add_argument("--delay-max", dest="delay_max", type=float, default=5.5)
    parser.add_argument("--output-csv", dest="output_xlsx", type=str, default="audios.xlsx", help="Ruta del CSV de salida")
    args = parser.parse_args()

    # Obtener session id (flag > env > default)
    sessionid = args.sessionid or os.getenv("INSTA_SESSIONID", "").strip() or DEFAULT_SESSIONID
    delay_min = min(args.delay_min, args.delay_max)
    delay_max = max(args.delay_min, args.delay_max)

    # Leer Excel
    # Normalizar ruta del Excel y validar existencia (limpiar comillas)
    raw_path = (args.profiles_xlsx or "").strip().strip('"').strip("'")
    # Normalizar separadores (por si viene con \\) y construir ruta absoluta y normalizada
    normalized_input = raw_path.replace('\\\\', '\\')
    excel_path = os.path.normpath(
        os.path.abspath(os.path.expandvars(os.path.expanduser(normalized_input)))
    )
    if not os.path.exists(excel_path):
        # Fallback 1: directorio del script
        candidate1 = os.path.normpath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), os.path.basename(raw_path))
        )
        if os.path.exists(candidate1):
            excel_path = candidate1
        else:
            # Fallback 2: directorio de trabajo actual
            candidate2 = os.path.normpath(
                os.path.join(os.getcwd(), os.path.basename(raw_path))
            )
            if os.path.exists(candidate2):
                excel_path = candidate2
            else:
                print(
                    f"[Error] No se encontró el archivo. Intentado: {excel_path}\n"
                    f" - Script dir: {candidate1}\n - CWD: {candidate2}",
                    file=sys.stderr,
                )
                return 2
    try:
        profiles_df = pd.read_excel(excel_path)
    except Exception as e:
        print(f"[Error] No se pudo leer el Excel de perfiles '{excel_path}': {e}", file=sys.stderr)
        return 2
    # Normalizar nombres de columnas y aceptar alternativas
    profiles_df.columns = [str(c).strip() for c in profiles_df.columns]
    available_cols_lower = {str(c).strip().lower(): c for c in profiles_df.columns}
    requested = str(args.profiles_col).strip().lower()
    candidate_cols = [requested, "profile_url", "url", "profile"]
    selected_col = None
    for c in candidate_cols:
        if c in available_cols_lower:
            selected_col = available_cols_lower[c]
            break
    if not selected_col:
        # Fallback: primera columna no vacía
        if len(profiles_df.columns) == 0:
            print("[Error] El Excel no tiene columnas", file=sys.stderr)
            return 2
        selected_col = profiles_df.columns[0]
        print(f"[Aviso] Usando la primera columna '{selected_col}' del Excel.")

    series = profiles_df[selected_col]
    # Si hay índices numéricos o columnas auxiliares, evitar errores de tipo
    raw_urls = [str(u).strip() for u in series.dropna().tolist() if str(u).strip()]
    # Deduplicar manteniendo orden
    seen_set: Set[str] = set()
    dedup_urls: List[str] = []
    for u in raw_urls:
        if u not in seen_set:
            seen_set.add(u)
            dedup_urls.append(u)

    # Normalizar URLs (@user, user, https)
    def normalize_profile_url(value: str) -> str:
        v = value.strip()
        if v.startswith("@"):
            v = v[1:]
        if v.startswith("http"):
            return v
        return f"https://www.instagram.com/{v.strip('/')}"

    profile_urls = [normalize_profile_url(u) for u in dedup_urls]

    driver = create_chrome_driver()
    try:
        add_session_cookie(driver, sessionid)

        audio_rows: List[Dict[str, Any]] = []
        seen_audio_ids: Set[str] = set()

        total_profiles = len(profile_urls)
        for pidx, purl in enumerate(profile_urls, start=1):
            print(f"Perfil {pidx}/{total_profiles}: {purl}")
            try:
                reel_links = collect_profile_reel_links(
                    driver=driver,
                    profile_url=purl,
                    max_reels=args.max_reels,
                    min_delay=delay_min,
                    max_delay=delay_max,
                )
            except Exception as e:
                print(f"  ⚠️ No se pudo obtener reels del perfil: {e}")
                continue

            profile_name = purl.split("/")[-1]
            total_reels = len(reel_links)
            for ridx, rlink in enumerate(reel_links, start=1):
                print(f"  Reel {ridx}/{total_reels}: {rlink}")
                try:
                    driver.get(rlink)
                    audio_tuple = extract_audio_from_reel(driver, delay_min, delay_max)
                    if not audio_tuple:
                        continue
                    audio_id, artist, song = audio_tuple
                    if not audio_id or audio_id in seen_audio_ids:
                        continue
                    seen_audio_ids.add(audio_id)
                    audio_rows.append({
                        "Audio ID": audio_id,
                        "Artist": artist,
                        "Song": song,
                        "Profile URL": purl,
                        "Name": profile_name,
                        "Reel URL": rlink,
                    })
                except Exception as e:
                    print(f"    ⚠️ Error leyendo audio del reel: {e}")
                    continue

        pd.DataFrame(audio_rows, columns=["Audio ID", "Artist", "Song","Profile URL","Name","Reel URL"]).to_excel(args.output_xlsx, index=False)
        print(f"📁 Guardado CSV: {args.output_xlsx} (filas: {len(audio_rows)})")
        return 0
    finally:
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(run())
