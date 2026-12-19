"""
GoodReads Dashboard Generator
Author: Muntakim Rahman
Description: Fetches Library Data from the Public GoodReads Shelf Widget
    (RSS Feeds Were Retired in October 2026) and Generates Visualizations using Altair.
    Dashboard is Exported as Responsive Vega-Lite JSONs alongside goodreads.csv / goodreads_reviews.csv.

Usage
-----
    python goodreads.py            # Fetch Fresh Data (Requires GOODREADS_USER_ID in .env)
    python goodreads.py --offline  # Regenerate Charts from Existing goodreads.csv (No Network)
"""

# Import Packages
import pandas as pd
import altair as alt

import json
import shutil
import sys
import re
import html
import time

import os
from dotenv import load_dotenv

import requests

from datetime import datetime
from typing import Optional


class GoodReadsClient:
    """Fetches Shelf Data via the Public GoodReads Blog Widget (No Auth Needed for Public Profiles)"""

    WIDGET_URL = "https://www.goodreads.com/review/custom_widget/{user_id}"
    BOOK_URL = "https://www.goodreads.com/book/show/{book_id}"
    SHELVES = ["read", "currently-reading", "to-read"]
    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    def __init__(self, user_id: str):
        self.user_id = user_id.strip()
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)

    def _unescapeWidget(self, js_string: str) -> str:
        """Undo JavaScript String Escapes Used in the Widget Payload"""
        return html.unescape(
            js_string
                .replace("\\n", "\n")
                .replace('\\"', '"')
                .replace("\\'", "'")
                .replace("\\/", "/")
        )

    def _innerText(self, markup: str) -> str:
        """Strip Tags and Collapse Whitespace from a Widget HTML Snippet"""
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup)).strip()

    def _parseBook(self, block: str, shelf: str) -> dict:
        """Parse a Single Widget Book Block into a Flat Record"""
        title_m = re.search(r'class="gr_custom_title_[^"]+"[\s\S]*?<a[^>]*>([\s\S]*?)</a>', block)
        author_m = re.search(r'class="gr_custom_author_[^"]+"[\s\S]*?<a[^>]*>([\s\S]*?)</a>', block)
        book_m = re.search(r"/books/\d+l/(\d+)", block)
        review_m = re.search(r'class="gr_custom_review_[^"]+">\s*([\s\S]*?)\s*</div>', block)
        rating_title_m = re.search(r'class="\s*staticStars[^"]*"\s+title="([^"]*)"', block)

        rating = len(re.findall(r"gr_flat_red_star_active", block))
        if (not rating) and rating_title_m:
            rating = {
                "did not like it": 1,
                "it was ok": 2,
                "liked it": 3,
                "really liked it": 4,
                "it was amazing": 5,
            }.get(rating_title_m.group(1).strip().lower(), 0)

        return {
            "Book Id": book_m.group(1) if book_m else "",
            "Title": self._innerText(title_m.group(1)) if title_m else "",
            "ISBN": "",
            "ISBN13": "",
            "Authors": self._innerText(author_m.group(1)) if author_m else "",
            "Publisher": "",
            "Year Published": "",
            "Date Added": "",
            "Date Read": "",
            "Number of Pages": "0",
            "My Rating": str(rating),
            "Average Rating": "0",
            "My Review": self._innerText(review_m.group(1)) if review_m else " ",
            "Spoiler": "",
            "Private Notes": "",
            "Owned Copies": "0",
            "Exclusive Shelf": shelf,
            "Read Count": "1" if (shelf == "read") else "0",
            "Bookshelves": shelf,
        }

    def getShelf(self, shelf: str) -> list:
        """Fetch a Shelf from the Public Widget (Capped at 100 Books)"""
        response = self.session.get(
            self.WIDGET_URL.format(user_id = self.user_id),
            params = {
                "shelf": shelf,
                "num_books": 100,
                "sort": "date_added",
                "order": "d",
                "widget_id": f"gr{re.sub(r'[^a-z0-9]', '', shelf)}{int(time.time())}",
            },
            timeout = 30,
        )
        response.raise_for_status()
        if response.headers.get("x-amzn-waf-action") == "challenge":
            raise RuntimeError(f"GoodReads WAF Challenge on '{shelf}' Shelf Widget")

        match = re.search(r"var widget_code = '(.*)'\s*\n\s*var widget_div", response.text, re.S)
        if not match:
            raise ValueError(f"Could Not Parse Widget Payload for '{shelf}' Shelf")

        html_src = self._unescapeWidget(match.group(1))
        blocks = re.split(r'<div class="gr_custom_each_container_[^"]+">', html_src)[1:]
        return [self._parseBook(block, shelf) for block in blocks]

    def _loadBackup(self, backup_csv: Optional[str]) -> tuple:
        """Index Existing CSV by Book Id and Title+Author for Metadata Merge"""
        by_id, by_title = {}, {}
        if (not backup_csv) or (not os.path.isfile(backup_csv)):
            return by_id, by_title

        prev = pd.read_csv(backup_csv, dtype = str).fillna("")
        for _, row in prev.iterrows():
            by_id[str(row.get("Book Id", "")).strip()] = row
            key = (str(row.get("Title", "")).strip().lower(), str(row.get("Authors", "")).strip().lower())
            if key[0]:
                by_title[key] = row
        return by_id, by_title

    def _mergeBackup(self, record: dict, by_id: dict, by_title: dict) -> dict:
        """Keep Dates / Pages / Average Rating from CSV; Prefer Longer Stored Reviews"""
        old = by_id.get(record["Book Id"])
        if old is None:
            old = by_title.get((record["Title"].strip().lower(), record["Authors"].strip().lower()))
        if old is None:
            return record

        for field in ["ISBN", "ISBN13", "Publisher", "Year Published", "Date Added", "Date Read",
                      "Number of Pages", "Average Rating"]:
            if (not str(record.get(field, "")).strip()) or (str(record.get(field, "")).strip() in {"0", "0.0"}):
                value = str(old.get(field, "") or "").strip()
                if value:
                    record[field] = value

        old_review = str(old.get("My Review", "") or "").strip()
        if len(old_review) > len(str(record.get("My Review", "")).strip()):
            record["My Review"] = old_review
        old_title = str(old.get("Title", "") or "").strip()
        if len(old_title) > len(str(record.get("Title", "")).strip()):
            record["Title"] = old_title
        return record

    def _getBookDetails(self, book_id: str) -> dict:
        """Fill Pages / Average Rating / Year from the Public Book Page"""
        details = {}
        if not book_id:
            return details

        try:
            response = self.session.get(self.BOOK_URL.format(book_id = book_id), timeout = 30)
            response.raise_for_status()
            if response.headers.get("x-amzn-waf-action") == "challenge":
                return details

            match = re.search(
                r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
                response.text,
            )
            if not match:
                return details

            state = json.loads(match.group(1))["props"]["pageProps"]["apolloState"]
            book = next(
                (
                    value for key, value in state.items()
                    if key.startswith("Book:") and isinstance(value, dict)
                    and str(value.get("legacyId")) == str(book_id)
                ),
                None,
            )
            if not book:
                return details

            book_details = book.get("details") or {}
            if book_details.get("numPages"):
                details["Number of Pages"] = str(book_details["numPages"])
            if book_details.get("publisher"):
                details["Publisher"] = str(book_details["publisher"])
            if book_details.get("isbn"):
                details["ISBN"] = str(book_details["isbn"])
            if book_details.get("isbn13"):
                details["ISBN13"] = str(book_details["isbn13"])
            published = book_details.get("publicationTime")
            if published:
                details["Year Published"] = datetime.utcfromtimestamp(published / 1000.0).strftime("%Y")

            work_ref = book.get("work") or {}
            work = state.get(work_ref.get("__ref"), {}) if isinstance(work_ref, dict) else {}
            average = (work.get("stats") or {}).get("averageRating")
            if average is not None:
                details["Average Rating"] = str(average)
        except (requests.RequestException, KeyError, ValueError, json.JSONDecodeError) as e:
            print(f"Failed to Get Book Details for {book_id}: {e}")
        return details

    def getLibrary(self, backup_csv: Optional[str] = None) -> pd.DataFrame:
        """Fetch All Shelves and Combine into a Single DataFrame"""
        records = []
        for shelf in self.SHELVES:
            shelf_records = self.getShelf(shelf)
            print(f"Fetched {len(shelf_records)} Books from '{shelf}' Shelf")
            records.extend(shelf_records)

        if not records:
            raise ValueError(
                f"No Books Found for GoodReads User {self.user_id}. "
                "Check that the Profile is Public and the User ID is Correct."
            )

        by_id, by_title = self._loadBackup(backup_csv)
        today = datetime.now().strftime("%Y/%m/%d")

        merged = []
        for record in records:
            record = self._mergeBackup(record, by_id, by_title)
            needs_details = (
                (not str(record.get("Average Rating", "")).strip()) or
                (str(record.get("Average Rating", "")).strip() in {"0", "0.0"}) or
                (not str(record.get("Number of Pages", "")).strip()) or
                (str(record.get("Number of Pages", "")).strip() in {"0"})
            )
            if needs_details and record["Book Id"]:
                record.update(self._getBookDetails(record["Book Id"]))
                time.sleep(1)

            if (record["Exclusive Shelf"] == "read") and (not str(record.get("Date Read", "")).strip()):
                record["Date Read"] = today
            if not str(record.get("Date Added", "")).strip():
                record["Date Added"] = today
            if not str(record.get("My Review", "")).strip():
                record["My Review"] = " "
            merged.append(record)

        df = pd.DataFrame(merged)
        df["My Rating"] = pd.to_numeric(df["My Rating"], errors = "coerce").fillna(0).astype(int)
        df["Average Rating"] = pd.to_numeric(df["Average Rating"], errors = "coerce").fillna(0.0)
        df["Number of Pages"] = pd.to_numeric(df["Number of Pages"], errors = "coerce").fillna(0).astype(int)
        return df

class GoodReadsDashboard:
    """Generates Responsive Vega-Lite Dashboards from GoodReads Library Data"""

    ORDERED_COLUMNS = [
        "Book Id", "Title", "ISBN", "ISBN13",
        "Authors", "Publisher", "Year Published",
        "Date Added", "Date Read", "Number of Pages",
        "My Rating", "Average Rating", "My Review",
        "Spoiler", "Private Notes",
        "Owned Copies", "Exclusive Shelf", "Read Count",
        "Bookshelves",
    ]

    def __init__(self, library_df: pd.DataFrame, username: str = "Muntakim"):
        self.username = username
        self.library_df = library_df[self.ORDERED_COLUMNS]

        read_df = self.library_df[self.library_df["Exclusive Shelf"] == "read"].copy()
        # Charts Need a Read Year — Fall Back to Date Added if GoodReads Has No Read Date
        read_df["Date Read"] = read_df["Date Read"].replace("", pd.NA).fillna(read_df["Date Added"])
        self.read_df = read_df[read_df["Date Read"].notna() & (read_df["Date Read"] != "")]

    def generateRatingsBarchart(self, width: int, height: int, settings: dict) -> alt.Chart:
        """Grouped Bar Chart — My Rating vs GoodReads Average per Book"""
        formatted_df = self.read_df.copy()
        formatted_df["SummarizedTitle"] = formatted_df["Title"].str.split(":").str[0]
        # Short Labels Can Collide (Two "Elon Musk" Books) and Vega Stacks Their Ratings Past 5
        dupes = formatted_df["SummarizedTitle"].duplicated(keep = False)
        formatted_df.loc[dupes, "SummarizedTitle"] = (
            formatted_df.loc[dupes, "SummarizedTitle"]
            + " ("
            + formatted_df.loc[dupes, "Authors"].str.split(",").str[0]
            + ")"
        )
        formatted_df["Date Read"] = formatted_df["Date Read"].str.split("/").str[0].astype(int)

        formatted_df.rename(
            columns = {
                "My Rating": self.username,
                "Average Rating": "GoodReads Average",
                "Date Read": "Year",
            },
            inplace = True
        )

        melted_df = pd.melt(
            formatted_df,
            id_vars = ["SummarizedTitle", "Title", "Authors", "Year"],
            value_vars = [self.username, "GoodReads Average"],
            var_name = "Reviewer",
            value_name = "Rating"
        )

        return alt.Chart(melted_df).mark_bar(size = settings["bar_size"]).encode(
            x = alt.X(
                "Rating:Q", title = "Rating",
                scale = alt.Scale(domain = [0, 5], clamp = True)
            ),
            y = alt.Y(
                "SummarizedTitle:N", title = "Book",
                sort = alt.EncodingSortField(field = "Rating", order = "descending"),
                axis = alt.Axis(labelLimit = settings["label_limit"]),
            ),
            color = alt.Color(
                "Reviewer:N",
                scale = alt.Scale(
                    domain = [self.username, "GoodReads Average"],
                    range = ["seagreen", "orange"]
                ),
                legend = alt.Legend(title = "Reviewer", symbolType = "square"),
            ),
            yOffset = "Reviewer:N",
            tooltip = [
                alt.Tooltip("Title", title = "Title"),
                alt.Tooltip("Authors", title = "Author(s)"),
                alt.Tooltip("Year", title = "Year Read"),
                alt.Tooltip("Reviewer", title = "Reviewer"),
                alt.Tooltip("Rating", title = "Rating"),
            ]
        ).properties(
            width = width,
            height = height,
            title = alt.Title(settings["ratings_title"], fontSize = settings["sub_title"]),
        )

    def generateYearBarchart(self, width: int, height: int, settings: dict) -> alt.Chart:
        """Annual Summary — Books Read per Year, Colored by Pages"""
        agg_df = self.read_df.copy()
        agg_df["Year Read"] = agg_df["Date Read"].str.split("/").str[0].astype(int)

        years_df = pd.DataFrame({"Year": range(agg_df["Year Read"].min(), agg_df["Year Read"].max() + 1)})
        agg_df = agg_df.groupby("Year Read")\
            .agg(Books = ("Title", "count"), Pages = ("Number of Pages", "sum"))\
            .reset_index()\
            .rename(columns = {"Year Read": "Year"})

        agg_df = pd.merge(years_df, agg_df, on = "Year", how = "left").fillna(0)
        agg_df["Books"] = agg_df["Books"].astype(int)
        agg_df["Pages"] = agg_df["Pages"].astype(int)
        agg_df.sort_values(by = "Year", inplace = True)

        return alt.Chart(agg_df).mark_bar().encode(
            x = alt.X("Year:N", title = "Year", axis = alt.Axis(labelAngle = settings["year_label_angle"])),
            y = alt.Y("Books:Q", title = "Books (#)"),
            color = alt.Color(
                "Pages:Q", title = "Pages (#)",
                scale = alt.Scale(scheme = "greens"),
                legend = alt.Legend(title = "Pages (#)"),
            ),
            tooltip = [
                alt.Tooltip("Year:O", title = "Year"),
                alt.Tooltip("Books:Q", title = "Books (#)"),
                alt.Tooltip("Pages:Q", title = "Pages (#)"),
            ]
        ).properties(
            width = width,
            height = height,
            title = alt.Title(settings["annual_title"], fontSize = settings["sub_title"]),
        )

    def generateDashboard(self, layout: str = "standard") -> alt.HConcatChart:
        """Generate Complete Dashboard

        Layouts
        -------
            Standard  → {username}_Standard.json (Desktop)
            Tablet    → {username}_Tablet.json (Tablet / Small Desktop)
            Landscape → {username}_Landscape.json (Mobile Landscape)
            Portrait  → {username}_Portrait.json (Mobile Portrait)
        """

        LAYOUTS = {
            "standard": dict(
                ratings_width = 300, ratings_height = 200,
                annual_width = 250, annual_height = 200,
                ratings_title = f"{self.username}'s Ratings", annual_title = "Annual Summary",
                sub_title = 24, top_title = 40, bar_size = 10, label_limit = 0,
                axis_label = 12, axis_title = 14, legend_label = 14, legend_title = 18,
                year_label_angle = -45, legend_orient = "right",
                padding = None, spacing = 20,
            ),
            "tablet": dict(
                ratings_width = 180, ratings_height = 160,
                annual_width = 120, annual_height = 160,
                ratings_title = f"{self.username}'s Ratings", annual_title = "Annual Summary",
                sub_title = 14, top_title = 18, bar_size = 6, label_limit = 80,
                axis_label = 8, axis_title = 10, legend_label = 8, legend_title = 9,
                year_label_angle = -45, legend_orient = "right",
                padding = {"left": 12, "right": 12, "top": 5, "bottom": 8}, spacing = 10,
            ),
            "landscape": dict(
                ratings_width = 200, ratings_height = 120,
                annual_width = 110, annual_height = 120,
                ratings_title = "Ratings", annual_title = "Annual",
                sub_title = 12, top_title = 14, bar_size = 5, label_limit = 60,
                axis_label = 7, axis_title = 9, legend_label = 6, legend_title = 8,
                year_label_angle = -45, legend_orient = "right",
                padding = {"left": 20, "right": 20, "top": 8, "bottom": 10}, spacing = 8,
            ),
            "portrait": dict(
                ratings_width = 90, ratings_height = 90,
                annual_width = 70, annual_height = 90,
                ratings_title = "Ratings", annual_title = "Annual",
                sub_title = 10, top_title = 12, bar_size = 4, label_limit = 50,
                axis_label = 7, axis_title = 8, legend_label = 7, legend_title = 8,
                year_label_angle = -45, legend_orient = "bottom",
                padding = {"left": 8, "right": 8, "top": 2, "bottom": 2}, spacing = 5,
            ),
        }

        # Fallback to Standard Layout if Unrecognized Layout Specified
        settings = LAYOUTS.get(layout.lower(), LAYOUTS["standard"])

        ratings_chart = self.generateRatingsBarchart(
            width = settings["ratings_width"], height = settings["ratings_height"], settings = settings
        )
        year_chart = self.generateYearBarchart(
            width = settings["annual_width"], height = settings["annual_height"], settings = settings
        )

        dashboard = alt.hconcat(
            ratings_chart,
            year_chart,
            spacing = settings["spacing"],
        ).properties(
            title = alt.TitleParams(
                text = f"{self.username}'s GoodReads Dashboard",
                anchor = "middle",
                fontSize = settings["top_title"],
            ),
        ).configure_view(
            strokeWidth = 1.5,
            strokeOpacity = 0,
        ).configure_axis(
            labelFontSize = settings["axis_label"],
            titleFontSize = settings["axis_title"],
        ).configure_legend(
            labelFontSize = settings["legend_label"],
            titleFontSize = settings["legend_title"],
            orient = settings["legend_orient"],
        )

        if settings["padding"] is not None:
            dashboard = dashboard.properties(padding = settings["padding"])

        return dashboard

    def save(self) -> None:
        """Save CSVs and All Responsive Dashboard Layouts

        Output Files
        -------------
            goodreads.csv (Cleaned Library Data)
            goodreads_reviews.csv (Read Books with Reviews — Rendered as Table in React)
            Charts/{username}_Standard.json (Desktop)
            Charts/{username}_Tablet.json (Tablet / Small Desktop)
            Charts/{username}_Landscape.json (Mobile Landscape)
            Charts/{username}_Portrait.json (Mobile Portrait)
        """
        script_dir = os.path.dirname(os.path.abspath(__file__))
        charts_dir = os.path.join(script_dir, "Charts")
        os.makedirs(charts_dir, exist_ok = True)

        # Save Cleaned Library CSV
        self.library_df.to_csv(os.path.join(script_dir, "goodreads.csv"), index = False)

        # Save Reviews CSV (Index Column Kept — React Table Parser Expects It)
        review_df = self.read_df[self.read_df["My Review"].str.strip() != ""][
            ["Book Id", "Title", "Authors", "Date Read", "Number of Pages", "My Rating", "My Review"]
        ].sort_values(by = "Date Read", ascending = False).reset_index(drop = True)
        review_df.to_csv(os.path.join(script_dir, "goodreads_reviews.csv"))

        # Generate and Save Responsive Layouts
        layout_labels = {
            "standard": "Standard",
            "tablet": "Tablet",
            "landscape": "Landscape",
            "portrait": "Portrait",
        }

        for layout, label in layout_labels.items():
            dashboard = self.generateDashboard(layout)
            spec_dict = dashboard.to_dict()
            spec_dict["background"] = None # Transparent
            spec_dict["$schema"] = "https://vega.github.io/schema/vega-lite/v5.20.1.json" # Match Vega-Lite Version Used by Altair

            out_path = os.path.join(charts_dir, f"{self.username}_{label}.json")
            with open(out_path, "w", encoding = "utf-8") as f:
                json.dump(spec_dict, f, indent = 2, ensure_ascii = False)
            print(f"Saved {out_path}")

        # Remove __pycache__
        pycache_path = os.path.join(script_dir, "__pycache__")
        if os.path.isdir(pycache_path):
            shutil.rmtree(pycache_path)


if __name__ == "__main__":
    _script_dir = os.path.dirname(os.path.abspath(__file__))
    load_dotenv(os.path.join(_script_dir, ".env"))

    OFFLINE = "--offline" in sys.argv
    USER_ID = os.getenv("GOODREADS_USER_ID")

    try:
        if OFFLINE:
            # Regenerate Charts from Existing goodreads.csv (No Network Needed)
            library_df = pd.read_csv(os.path.join(_script_dir, "goodreads.csv"), dtype = str).fillna("")
            library_df["My Rating"] = pd.to_numeric(library_df["My Rating"], errors = "coerce").fillna(0).astype(int)
            library_df["Average Rating"] = pd.to_numeric(library_df["Average Rating"], errors = "coerce").fillna(0.0)
            library_df["Number of Pages"] = pd.to_numeric(library_df["Number of Pages"], errors = "coerce").fillna(0).astype(int)
        else:
            if not USER_ID:
                raise ValueError(
                    "Missing GOODREADS_USER_ID. Create .env File With:\n"
                    "  GOODREADS_USER_ID = your_numeric_user_id\n"
                    "Find It in Your Profile URL: goodreads.com/user/show/<USER_ID>-name\n"
                    "(Profile Must Be Public — Or Run with --offline to Reuse goodreads.csv)"
                )
            client = GoodReadsClient(USER_ID)
            library_df = client.getLibrary(backup_csv = os.path.join(_script_dir, "goodreads.csv"))

        GoodReadsDashboard(library_df).save()
        print("GoodReads Dashboard Generated Successfully!")

    except Exception as e:
        print(f"Error During Execution: {e}")
        csv_path = os.path.join(_script_dir, "goodreads.csv")
        if (not OFFLINE) and os.path.isfile(csv_path):
            print("Loading Data from CSV File: goodreads.csv")
            library_df = pd.read_csv(csv_path, dtype = str).fillna("")
            library_df["My Rating"] = pd.to_numeric(library_df["My Rating"], errors = "coerce").fillna(0).astype(int)
            library_df["Average Rating"] = pd.to_numeric(library_df["Average Rating"], errors = "coerce").fillna(0.0)
            library_df["Number of Pages"] = pd.to_numeric(library_df["Number of Pages"], errors = "coerce").fillna(0).astype(int)
            GoodReadsDashboard(library_df).save()
            print("GoodReads Dashboard Generated from Backup CSV")
        else:
            raise
