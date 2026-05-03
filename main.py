import os
import time
import argparse
import yaml
import csv
import random
import requests
import datetime
import json
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from seleniumbase import SB

# --- CONFIGURATION ---
USER_DATA_DIR = os.path.join(os.getcwd(), "immobiliare_profile")
TRANSACTION_MAP = {
    "buy": "vendita-case", 
    "rent-flat": "affitto-case", 
    "rent-room": "affitto-stanze"
}

def get_timestamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

def download_listing_images(image_urls, listing_id, base_img_folder):
    listing_folder = os.path.join(base_img_folder, str(listing_id))
    os.makedirs(listing_folder, exist_ok=True)
    
    # CRITICAL: Added Referer and fixed headers to bypass 403 errors
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://www.immobiliare.it/",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    }

    saved_paths = []
    # Filter out None values and limit to 15
    valid_urls = [u for u in image_urls if u][:15]

    for i, url in enumerate(valid_urls):
        try:
            # Convert thumbnails/medium to highest res xxl
            # Immobiliare URLs usually look like .../image/12345/xxs-c.jpg
            target_url = re.sub(r'/(xxs-c|m-c|xs-c|s-c|cover-m-c)\.jpg', '/xxl.jpg', url)
            
            response = requests.get(target_url, headers=headers, timeout=15)
            
            # If XXL doesn't exist, try the original URL
            if response.status_code != 200:
                response = requests.get(url, headers=headers, timeout=15)

            if response.status_code == 200:
                ext = ".jpg" # Default
                if "image/webp" in response.headers.get("Content-Type", ""): ext = ".webp"
                
                file_name = f"{i+1}{ext}"
                with open(os.path.join(listing_folder, file_name), "wb") as f:
                    f.write(response.content)
                saved_paths.append(file_name)
            
            time.sleep(random.uniform(0.3, 0.7))
        except Exception as e:
            print(f"      ⚠️ Image {i} download error: {e}")
            continue
            
    return f"images/{listing_id}/" if saved_paths else "failed"

# --- STABLE PARSING LOGIC ---

def extract_card_data(li_soup):
    try:
        item_id = li_soup.get("id")
        if not item_id or not item_id.isdigit(): return None
        
        link_el = li_soup.select_one('a[href*="/annunci/"]')
        title = link_el.get('title') or link_el.text.strip()
        url = urljoin("https://www.immobiliare.it", link_el.get("href"))
        
        price_el = li_soup.select_one('.Price_price__kHY5L, [class*="Price_price"]')
        price = price_el.text.strip() if price_el else "N/A"
        
        feature_divs = li_soup.select('div[aria-label]')
        features = [f.get("aria-label") for f in feature_divs]

        # Grab thumbnail just in case deep scrape is off
        img_el = li_soup.select_one('img[src*="im-cdn.it"]')
        thumb = img_el.get("src") if img_el else None

        return {
            "id": item_id,
            "title": title,
            "url": url,
            "price": price,
            "features": " | ".join(features),
            "thumb": thumb
        }
    except Exception as e:
        return None

def extract_deep_details(html_source):
    details = {"description": "", "all_features": "", "image_urls": []}
    try:
        soup = BeautifulSoup(html_source, "html.parser")
        script_tag = soup.find("script", id="__NEXT_DATA__")
        
        if script_tag:
            data = json.loads(script_tag.string)
            # Correct path based on your Paste file
            detail_data = data.get("props", {}).get("pageProps", {}).get("detailData", {}).get("realEstate", {})
            
            details["description"] = detail_data.get("description", "")
            
            # The properties list often contains the actual feature tags
            properties = detail_data.get("properties", [])
            if properties:
                main_prop = properties[0]
                # Extract structured features
                feats = []
                for f in main_prop.get("primaryFeatures", []):
                    if f.get("name"): feats.append(f.get("name"))
                details["all_features"] = " | ".join(feats)
                
                # Extract photos
                photos = main_prop.get("multimedia", {}).get("photos", [])
                if not photos: # Fallback: sometimes multimedia is directly under detail_data
                    photos = detail_data.get("multimedia", {}).get("photos", [])
                
                for p in photos:
                    u_map = p.get("urls", {})
                    # Prefer large, then medium
                    best_url = u_map.get("large") or u_map.get("medium") or u_map.get("small")
                    if best_url:
                        details["image_urls"].append(best_url)
            
    except Exception as e:
        print(f"      ⚠️ JSON Data Parse failed: {e}")
    return details

# --- ENGINE ---

def run_system(targets, transaction, filters, scenario_name, deep_scrape=False):
    timestamp = get_timestamp()
    root_folder = os.path.join("scraped_data", f"{scenario_name}_{timestamp}")
    img_root = os.path.join(root_folder, "images")
    os.makedirs(img_root, exist_ok=True)
    csv_path = os.path.join(root_folder, "listings.csv")

    with SB(uc=True, user_data_dir=USER_DATA_DIR) as sb:
        for target in targets:
            current_url = f"https://www.immobiliare.it/{TRANSACTION_MAP[transaction]}/{target}/?{filters}"
            
            while current_url:
                print(f"\n🌐 Page: {current_url}")
                sb.open(current_url)
                time.sleep(random.uniform(5, 7))
                
                if "captcha" in sb.get_page_source().lower():
                    input("🚨 Solve Captcha manually in the browser, then press Enter here...")

                soup = BeautifulSoup(sb.get_page_source(), "html.parser")
                results_container = soup.select_one('ul[data-cy="listing-search-results"]')
                
                if not results_container:
                    print("❌ Results not found. Ending target.")
                    break
                    
                cards = results_container.select('li[id]')
                page_data = []

                for card in soup.select('li[id]'):
                    item = extract_card_data(card)
                    if item: page_data.append(item)

                if page_data:
                    for item in page_data:
                        if deep_scrape:
                            print(f"   🔎 Detail: {item['id']}")
                            sb.open(item['url'])
                            time.sleep(random.uniform(3, 5))
                            
                            deep_info = extract_deep_details(sb.get_page_source())
                            item.update(deep_info)
                            # Remove temp thumb if we found better images
                            item.pop('thumb', None) 
                            img_list = item.pop('image_urls', [])
                        else:
                            # If not deep scraping, just use the thumb we found on the card
                            img_list = [item.pop('thumb')] if item.get('thumb') else []
                            item['description'] = "N/A"
                            item['all_features'] = item.get('features', '')

                        item['images_folder'] = download_listing_images(img_list, item['id'], img_root)

                    # Save progress
                    file_exists = os.path.isfile(csv_path)
                    with open(csv_path, "a", newline='', encoding='utf-8') as f:
                        writer = csv.DictWriter(f, fieldnames=page_data[0].keys())
                        if not file_exists: writer.writeheader()
                        writer.writerows(page_data)
                    print(f"✅ Saved {len(page_data)} listings.")

                # Next Page logic
                next_btn = soup.select_one('div[data-cy="pagination-next"] a')
                if next_btn and "pag=" in next_btn.get("href", ""):
                    current_url = urljoin("https://www.immobiliare.it", next_btn.get("href"))
                else:
                    current_url = None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-c", "--config", required=True)
    args = parser.parse_args()

    with open(args.config, "r") as f:
        conf = yaml.safe_load(f)
    
    run_system(
        targets=conf.get('targets', []),
        transaction=conf.get('transaction_type', 'buy'),
        filters=conf.get('url_filters', ''),
        scenario_name=os.path.splitext(os.path.basename(args.config))[0],
        deep_scrape=conf.get('deep_scrape', False)
    )

if __name__ == "__main__":
    main()
