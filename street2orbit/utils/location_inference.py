"""
Location inference using LLM and coordinate conversion
"""

import os
import re
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.config import  OUTPUT_BASE, MAP_FILENAME
from utils.location2coord import get_coordinates_with_retry, get_coordinates_googlemaps
from utils.coord2image import save_map_for_location


def infer_location_name(extracted_texts, related_terms=None):
    # 1. Junk filters (Ignore these generic terms)
    junk_sites = ["instagram", "reddit", "airbnb", "bring a trailer", "facebook"]

    # 2. Location-specific keywords to look for
    geo_indicators = [
        "located in", "neighborhood of", "in southeast", "city",
        "university", "college", "maryland", "carlisle", "washington dc"
    ]

    if not extracted_texts:
        return "Unknown location"


    candidates = []

    for item in extracted_texts:
        if isinstance(item, tuple) and len(item) == 2:
            text, url = item
            url = url.lower()
        elif isinstance(item, dict):
            text = item.get("text", "")
            url = item.get("source_url", "").lower()


        # Skip junk sites entirely if possible
        if any(junk in url for junk in junk_sites):
            continue

        # Priority 1: Wikipedia
        if "wikipedia.org" in url:
            match = re.search(r"Wikipedia:\s*(.*)", text)
            if match: return match.group(1).strip()

        # Priority 2: Extract geographic clues from text
        # Look for patterns like "Located in [Place]" or "[Place], [State]"

        # Look for: Number (optional) + Capitalized Words + (Street|Place|Road|Lane) + City
        address_pattern = r"(\d+\s+)?([A-Z][\w\s]+ (?:Street|St|Road|Rd|Place|Pl|Avenue|Ave|Lane|Ln|Drive|Dr),?\s+[A-Z][\w\s]+)"
        addr_match = re.search(address_pattern, text)
        if addr_match:
            candidates.append((addr_match.group(0).strip(), 15))  # Highest score

        geo_match = re.search(r"Located in (?:the )?([\w\s,]+(?:DC|Maryland|London|UK|USA|City|Street))", text,re.I)
        if geo_match:
            candidates.append((geo_match.group(1).strip(), 10))  # High score

        # Priority 3: First line if it contains a Geo Indicator
        first_line = text.split('\n')[0].strip()
        if any(indicator in first_line.lower() for indicator in geo_indicators):
            candidates.append((first_line, 5))

    # 3. Use related terms if they look like places
    if related_terms:
        for term in related_terms:
            if any(ind in term.lower() for ind in geo_indicators):
                candidates.append((term, 8))

    # 4. Final Decision
    if candidates:
        # Sort by score descending
        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[0][0]

    # Fallback to the cleanest version of the first text
    fallback = extracted_texts[0][0].split('\n')[0]
    return re.sub(r'\|.*', '', fallback).strip()  # Remove suffixes like "| Archello"


def process_location(location, image_path, is_workshop=False, related_terms=None):
    """
    Convert location to coordinates and generate map image.
    
    Args:
        location: Inferred location name
        image_path: Path to original image
        is_workshop: Workshop mode flag
        related_terms: List of related search terms
        
    Returns:
        dict: Result info with coordinates, address, map image path
    """
    folder_name = os.path.basename(os.path.dirname(image_path))
    results_dir = os.path.join(OUTPUT_BASE, folder_name)
    os.makedirs(results_dir, exist_ok=True)
    
    result_info = {
        "location": location,
        "coordinates": None,
        "formatted_address": None,
        "map_image": None,
        "success": False
    }
    
    if not location or location.lower().startswith("failed") or location.lower() == "unknown location":
        return result_info
    
    try:
        lat, lng, address = None, None, None
        
        # Try related terms first
        if related_terms:
            for term in related_terms:
                try:
                    lat, lng, address = get_coordinates_googlemaps(term, verbose=False)
                    if lat and lng:
                        result_info["coordinates"] = (lat, lng)
                        result_info["formatted_address"] = address
                        result_info["location_source"] = f"related_term:{term}"
                        break
                except:
                    continue
        
        # Try original location
        if not lat or not lng:
            lat, lng, address = get_coordinates_with_retry(location, try_variants=True)
            if lat and lng:
                result_info["coordinates"] = (lat, lng)
                result_info["formatted_address"] = address
                result_info["location_source"] = "original_location"
        
        # Generate map image
        if lat and lng:
            map_path = save_map_for_location(
                location_name=location,
                lat=lat,
                lng=lng,
                folder_path=results_dir,
                filename=MAP_FILENAME,
                street_image_path=None if is_workshop else image_path
            )
            if map_path:
                result_info["map_image"] = map_path
                result_info["success"] = True
        
    except Exception as e:
        pass
    
    return result_info

