"""
Main script for location inference from street view images
"""

import os
import sys
import traceback
import time
import numpy as np
import json


# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config.config import *
from utils.text_extractor import extract_text_from_url
from utils.selenium_utils import (
    initialize_chrome_driver,
    create_temp_chrome_dir,
    cleanup_chrome_processes,
    google_image_search,
    google_lens_search,
    extract_related_searches,
    cleanup_temp_dir
)
from utils.file_utils import save_results_to_file
from utils.location_inference import process_location
from utils.location_inference import infer_location_name

def main():
    """Main execution function"""
    latencies = {}
    latency_path = os.path.join(OUTPUT_BASE, "latency_results.json")

    temp_dir = create_temp_chrome_dir()
    cleanup_chrome_processes()

    try:
        import argparse
        parser = argparse.ArgumentParser(description='Process street view images for location inference.')
        parser.add_argument('--reprocess-missing', action='store_true',
                            help='Reprocess only images without map files')
        args = parser.parse_args()
        
        if not os.path.exists(INPUT_FOLDER):
            print(f"Error: Folder {INPUT_FOLDER} does not exist.")
            sys.exit(1)

        try:
            subdirs = [entry.name for entry in os.scandir(INPUT_FOLDER)
                       if entry.is_dir() and not entry.name.startswith('.')]
        except FileNotFoundError:
            print(f"Error: The path {INPUT_FOLDER} was not found.")
            sys.exit(1)

        if not subdirs:
            print(f"Error: No valid subdirectories found in {INPUT_FOLDER}.")
            sys.exit(1)


        if args.reprocess_missing:
            dirs_to_process = []
            for folder in subdirs:
                # 1. Reset flag for EVERY folder
                needs_reprocessing = False

                result_dir = os.path.join(OUTPUT_BASE, folder)
                map_file = os.path.join(result_dir, MAP_FILENAME)
                result_json = os.path.join(result_dir, "results.json")  # Check your actual filename

                # 2. Check physical existence
                if not os.path.exists(result_dir) or not os.path.exists(map_file):
                    needs_reprocessing = True

                # 3. Check data quality (if file exists, is it "Unknown"?)
                elif os.path.exists(result_json):
                    try:
                        with open(result_json, 'r') as f:
                            data = json.load(f)
                            loc = data.get("inferred_location", "")
                            if loc in [None, "Unknown", "", "null"]:
                                needs_reprocessing = True
                    except Exception:
                        needs_reprocessing = True  # If JSON is corrupt, reprocess it

                if needs_reprocessing:
                    dirs_to_process.append(folder)

            selected_dirs = dirs_to_process
        else:
            selected_dirs = subdirs

        os.makedirs(OUTPUT_BASE, exist_ok=True)
        all_results = {}
        
        # Initialize Chrome WebDriver
        driver = initialize_chrome_driver(temp_dir)
        
        # Process each folder
        for i, subdir in enumerate(selected_dirs, 1):
            start_time = time.perf_counter()

            folder_path = os.path.join(INPUT_FOLDER, subdir)
            # Define supported extensions
            valid_extensions = ('.jpg', '.jpeg', '.png', '.webp', '.JPG', '.JPEG', '.PNG')

            files = os.listdir(folder_path)
            image_files = [f for f in files if f.lower().endswith(valid_extensions)]

            if not image_files:
                continue

            # Pick the best candidate (e.g., the one closest to TARGET_IMAGE or just the first one)
            actual_image_name = image_files[0]
            image_path = os.path.join(folder_path, actual_image_name)
            print(f"\nProcessing folder {i}/{len(selected_dirs)}: {subdir}")
            
            # Collect data from image
            all_related_terms = set()
            all_extracted_texts = []
            
            # Google image search
            search_results = google_image_search(driver, image_path)
            related_terms = extract_related_searches(driver, max_count=MAX_RELATED_TERMS)
            if related_terms:
                all_related_terms.update(related_terms)
            
            # Try Google Lens if image search failed
            if not search_results:
                search_results = google_lens_search(driver, image_path)
            
            # Extract text from search results
            if search_results:
                urls = [url for url, _ in search_results]
                prioritized_urls = []
                
                # Prioritize Wikipedia/Wikidata URLs
                for url in urls:
                    if "wikidata.org" in url.lower() or "wikipedia.org" in url.lower():
                        prioritized_urls.append(url)
                for url in urls:
                    if url not in prioritized_urls:
                        prioritized_urls.append(url)
                
                # Extract text from URLs
                processed_count = 0
                for url_index, url in enumerate(prioritized_urls[:MAX_URLS_PER_IMAGE], 1):
                    try:
                        extracted_text = extract_text_from_url(url, timeout=TEXT_EXTRACTION_TIMEOUT)
                        if not extracted_text.startswith("Text Extraction Failed") and not extracted_text.startswith("Text extraction failed"):
                            all_extracted_texts.append((extracted_text, url))
                            processed_count += 1
                            if processed_count >= MIN_TEXT_EXTRACTION:
                                break
                    except Exception as e:
                        continue
            
            if not all_extracted_texts:
                print(f"Warning: No extracted texts found for {subdir}. Skipping.")
                continue
            
            all_related_terms = list(all_related_terms)
            
            # Save related search terms
            if all_related_terms:
                related_dir = os.path.join(OUTPUT_BASE, subdir)
                os.makedirs(related_dir, exist_ok=True)
                related_file = os.path.join(related_dir, "related_searches.txt")
                with open(related_file, "w", encoding="utf-8") as f:
                    f.write("\n".join(all_related_terms))
            
            # Location inference and map generation
            print(f"All extracted texts: {all_extracted_texts}")
            print(f"Related texts: {all_related_terms}")

            if not all_extracted_texts:
                print(f"Warning: No extracted texts for {subdir}.")
                continue

            location = infer_location_name(all_extracted_texts, all_related_terms)
            print(f"We have found location: {location}")
            if not location or location == "Unknown":
                continue

            print(f"Processing location to map...")
            location_info = process_location(location, image_path, is_workshop=False, related_terms=all_related_terms)

            end_time = time.perf_counter()

            latencies[subdir] = end_time - start_time


            print(f'The latencies for {subdir} are: {latencies}')


            # Save results
            result_file = save_results_to_file(
                extracted_texts=all_extracted_texts,
                location=location,
                image_path=image_path,
                additional_info=location_info
            )
            
            all_results[subdir] = {
                "image_path": image_path,
                "inferred_location": location,
                "coordinates": location_info.get("coordinates"),
                "map_image": location_info.get("map_image")
            }
            
            print(f"[{subdir}] Complete: {location}")

            if latencies:
                latency_values = list(latencies.values())  # Extract only the numbers
                stats = {
                    "total_images": len(latencies),
                    "avg_latency_sec": np.mean(latency_values),
                    "max_latency_sec": np.max(latency_values),
                    "min_latency_sec": np.min(latency_values),
                    "individual_latencies": latencies  # Better name than raw_latencies
                }
                with open(latency_path, "w") as f:
                    json.dump(stats, f, indent=4)
                print(f"\n✅ Stats saved! Average: {stats['avg_latency_sec']:.2f}s")


        # Close WebDriver
        try:
            driver.quit()
        except:
            pass

        # Print summary
        print("\n========== FINAL RESULTS ==========")
        for item_id, info in all_results.items():
            loc_str = info['inferred_location']
            coord_str = f" ({info['coordinates'][0]}, {info['coordinates'][1]})" if info.get('coordinates') else ""
            map_str = " [Map: OK]" if info.get('map_image') else ""
            print(f"[{item_id}]: {loc_str}{coord_str}{map_str}")
        
    except Exception as e:
        print(f"Error occurred: {e}")
        traceback.print_exc()
    finally:
        cleanup_temp_dir(temp_dir)

if __name__ == "__main__":
    main()

