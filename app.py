"""Turnitin AI Report Demonstration Web Application.

Demonstrates how a masked asterisk ('*') AI percentage indicator in a text-based
PDF report can be visually replaced with an arbitrary percentage (0% to 19%)
without knowing or recovering the underlying score.

All processing is performed strictly in memory with zero permanent storage.
"""

from __future__ import annotations

import io
import math
import os
import re
from dataclasses import dataclass
from typing import Any

import fitz  # PyMuPDF
from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
MIN_PERCENTAGE = 0
MAX_PERCENTAGE = 19
DISCLAIMER_TEXT = "SIMULATED RESULT \u2014 NOT AN AUTHENTIC TURNITIN SCORE"

AI_CONTEXT_KEYWORDS = (
    "detected as ai",
    "ai writing",
    "ai-generated",
    "ai writing overview",
    "ai detection",
    "how much of this submission",
)

FOOTNOTE_STARTER_RE = re.compile(
    r"^\s*\*\s+(?:the|this|a|an|note|caution|percentage|percentages|scores?|"
    r"submissions?|values?|in|for|when|if|we|it|all|any|some|indicates?|"
    r"represents?|between|less|below|under|see|disclaimer|important)\b",
    re.IGNORECASE,
)

ASTERISK_PERCENT_RE = re.compile(r"\*\s*%")


class ReportValidationError(ValueError):
    """Raised when an uploaded file fails validation or safe layout detection."""


@dataclass
class SpanInfo:
    """Represents a single text span extracted from a PDF page."""

    page_index: int
    block_index: int
    line_index: int
    span_index: int
    text: str
    bbox: tuple[float, float, float, float]
    origin: tuple[float, float]
    size: float
    font: str
    flags: int
    color: int
    line_text: str
    line_bbox: tuple[float, float, float, float]


@dataclass
class AsteriskCandidate:
    """Represents a candidate asterisk AI percentage field on a PDF page."""

    span: SpanInfo
    paired_percent_span: SpanInfo | None
    score: int
    has_percent_symbol: bool
    display_token: str
    context_label: str


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE_BYTES


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_err: RequestEntityTooLarge):
    """Return a clean JSON error when an upload exceeds 10 MB."""
    return (
        jsonify({"error": "File exceeds the 10 MB maximum upload limit."}),
        413,
    )


def _int_color_to_rgb(color_int: int) -> tuple[float, float, float]:
    """Convert PyMuPDF 24-bit integer sRGB color to normalized (r, g, b) tuple."""
    r = ((color_int >> 16) & 0xFF) / 255.0
    g = ((color_int >> 8) & 0xFF) / 255.0
    b = (color_int & 0xFF) / 255.0
    return (r, g, b)


def _choose_standard_font(original_font: str, flags: int) -> str:
    """Map an embedded PDF font name/flags to a clean Base14 sans-serif font."""
    lower = (original_font or "").lower()
    is_bold = bool(flags & 16) or any(
        token in lower for token in ("bold", "black", "heavy", "semibold", "demi", "medium")
    )
    is_italic = bool(flags & 2) or any(token in lower for token in ("italic", "oblique"))
    if is_bold and is_italic:
        return "hebi"
    if is_bold:
        return "hebo"
    if is_italic:
        return "heit"
    return "helv"


def _validate_pdf_upload(file_storage) -> tuple[str, bytes]:
    """Validate uploaded file metadata, size, and PDF magic bytes."""
    if file_storage is None or not file_storage.filename:
        raise ReportValidationError("Please select a PDF file to upload.")

    safe_name = secure_filename(file_storage.filename)
    if not safe_name or not safe_name.lower().endswith(".pdf"):
        raise ReportValidationError("Unsupported file type. Please upload a valid .pdf file.")

    pdf_bytes = file_storage.read()
    if not pdf_bytes:
        raise ReportValidationError("The uploaded file is empty.")

    if len(pdf_bytes) > MAX_FILE_SIZE_BYTES:
        raise ReportValidationError("File exceeds the 10 MB maximum upload limit.")

    # PDF files must begin with %PDF- (allow up to 1024 bytes leading offset per spec).
    header_window = pdf_bytes[:1024]
    if b"%PDF-" not in header_window:
        raise ReportValidationError(
            "Invalid PDF file. The uploaded file does not have a valid PDF header."
        )

    return safe_name, pdf_bytes


def _open_pdf_safely(pdf_bytes: bytes) -> fitz.Document:
    """Open PDF bytes safely with PyMuPDF and reject empty or encrypted documents."""
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ReportValidationError(
            "Could not read this PDF file. It may be corrupted or malformed."
        ) from exc

    if doc.is_encrypted and doc.needs_pass:
        doc.close()
        raise ReportValidationError(
            "This PDF is password-protected. Please upload an unlocked PDF report."
        )

    if len(doc) == 0:
        doc.close()
        raise ReportValidationError("The uploaded PDF contains no pages.")

    return doc


def _extract_page_spans(doc: fitz.Document, max_pages: int = 3) -> tuple[list[SpanInfo], str]:
    """Extract structured spans and combined text from the opening pages."""
    spans: list[SpanInfo] = []
    text_chunks: list[str] = []

    pages_to_scan = min(len(doc), max_pages)
    for page_idx in range(pages_to_scan):
        page = doc[page_idx]
        text_dict: dict[str, Any] = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
        page_text = page.get_text("text") or ""
        text_chunks.append(page_text)

        for b_idx, block in enumerate(text_dict.get("blocks", [])):
            if block.get("type", 0) != 0:
                continue
            for l_idx, line in enumerate(block.get("lines", [])):
                raw_spans = line.get("spans", [])
                line_text = "".join(s.get("text", "") for s in raw_spans)
                line_bbox = tuple(line.get("bbox", (0.0, 0.0, 0.0, 0.0)))
                for s_idx, span in enumerate(raw_spans):
                    spans.append(
                        SpanInfo(
                            page_index=page_idx,
                            block_index=b_idx,
                            line_index=l_idx,
                            span_index=s_idx,
                            text=span.get("text", ""),
                            bbox=tuple(span.get("bbox", (0.0, 0.0, 0.0, 0.0))),
                            origin=tuple(span.get("origin", (0.0, 0.0))),
                            size=float(span.get("size", 11.0)),
                            font=str(span.get("font", "")),
                            flags=int(span.get("flags", 0)),
                            color=int(span.get("color", 0)),
                            line_text=line_text,
                            line_bbox=line_bbox,
                        )
                    )

    return spans, "\n".join(text_chunks)


def _rect_distance(b1: tuple[float, float, float, float], b2: tuple[float, float, float, float]) -> float:
    """Compute shortest Euclidean distance between two bounding boxes."""
    dx = max(0.0, max(b1[0] - b2[2], b2[0] - b1[2]))
    dy = max(0.0, max(b1[1] - b2[3], b2[1] - b1[3]))
    return math.hypot(dx, dy)


def _find_target_asterisk(doc: fitz.Document) -> AsteriskCandidate:
    """Safely identify the single primary Turnitin AI percentage asterisk field."""
    spans, combined_text = _extract_page_spans(doc, max_pages=3)
    stripped_text = re.sub(r"\s+", "", combined_text)
    if len(stripped_text) < 25:
        raise ReportValidationError(
            "No selectable text was found in this PDF. Scanned or image-only PDFs are not supported."
        )

    lower_text = combined_text.lower()
    has_ai_context = any(keyword in lower_text for keyword in AI_CONTEXT_KEYWORDS) or (
        "turnitin" in lower_text and ("ai" in lower_text or "submission" in lower_text)
    )
    if not has_ai_context:
        raise ReportValidationError(
            "This PDF does not appear to be a Turnitin AI writing report. "
            "No AI report indicators were found."
        )

    # Index spans by (page_index, block_index, line_index) for neighbor lookup.
    spans_by_line: dict[tuple[int, int, int], list[SpanInfo]] = {}
    ai_context_spans: list[SpanInfo] = []
    for sp in spans:
        spans_by_line.setdefault((sp.page_index, sp.block_index, sp.line_index), []).append(sp)
        sp_lower = sp.text.lower()
        if any(kw in sp_lower for kw in ("detected as ai", "ai writing", "ai-generated", "ai detection")):
            ai_context_spans.append(sp)

    # Also build line-level context entries (since "detected as AI" may span words).
    ai_context_lines: list[tuple[int, tuple[float, float, float, float], str]] = []
    for (p_idx, _b_idx, _l_idx), line_spans in spans_by_line.items():
        if not line_spans:
            continue
        l_text = line_spans[0].line_text.lower()
        if any(
            kw in l_text
            for kw in (
                "detected as ai",
                "ai writing",
                "ai-generated",
                "ai detection",
                "how much of this submission",
            )
        ):
            ai_context_lines.append((p_idx, line_spans[0].line_bbox, l_text))

    candidates: list[AsteriskCandidate] = []

    for sp in spans:
        if "*" not in sp.text:
            continue

        # Reject decorative or multi-asterisk markers (e.g., ***, **Note).
        if "**" in sp.text:
            continue

        line_clean = sp.line_text.strip()
        line_lower = line_clean.lower()

        # Reject explanatory footnotes unless they explicitly contain "detected as ai".
        if FOOTNOTE_STARTER_RE.match(line_clean) and "detected as ai" not in line_lower:
            continue

        if len(line_clean) > 85 and "detected as ai" not in line_lower:
            continue

        # Reject lines that look like bulleted/footnote sentences starting with "* Word ...".
        if re.match(r"^\*\s+[A-Za-z]{2,}", line_clean) and not any(
            kw in line_lower for kw in ("detected as ai", "ai-generated", "ai writing")
        ):
            words = line_clean.split()
            if len(words) >= 4:
                continue

        line_spans = spans_by_line.get((sp.page_index, sp.block_index, sp.line_index), [])
        next_span: SpanInfo | None = None
        for idx, candidate_sp in enumerate(line_spans):
            if candidate_sp is sp and idx + 1 < len(line_spans):
                next_span = line_spans[idx + 1]
                break

        has_inline_percent = bool(ASTERISK_PERCENT_RE.search(sp.text))
        paired_percent_span: SpanInfo | None = None
        if not has_inline_percent and sp.text.strip() == "*" and next_span is not None:
            if next_span.text.lstrip().startswith("%"):
                paired_percent_span = next_span

        has_percent = has_inline_percent or (paired_percent_span is not None)

        # Standalone "*" without "%" is only safe if very clearly a large KPI or adjacent to AI label.
        if not has_percent and sp.text.strip() != "*":
            # e.g., "word*" or "note *" inside body prose
            continue

        page_rect = doc[sp.page_index].rect
        page_height = page_rect.height or 792.0

        # Measure proximity to AI context labels on the same page.
        nearest_detected_dist = float("inf")
        nearest_ai_dist = float("inf")
        nearest_label = ""
        for p_idx, ctx_bbox, ctx_text in ai_context_lines:
            if p_idx != sp.page_index:
                continue
            dist = _rect_distance(sp.bbox, ctx_bbox)
            if "detected as ai" in ctx_text and dist < nearest_detected_dist:
                nearest_detected_dist = dist
                nearest_label = "detected as AI"
            if dist < nearest_ai_dist:
                nearest_ai_dist = dist
                if not nearest_label:
                    nearest_label = ctx_text.strip()[:48]

        # Score the candidate.
        score = 0
        if has_percent:
            score += 45

        if nearest_detected_dist <= 140.0:
            score += 40
        elif nearest_ai_dist <= 180.0:
            score += 25
        elif nearest_ai_dist <= 280.0:
            score += 10

        if sp.size >= 16.0:
            score += 25
        elif sp.size >= 12.0:
            score += 12
        elif sp.size < 10.0 and "detected as ai" not in line_lower:
            score -= 30

        is_bold = bool(sp.flags & 16) or any(
            tok in sp.font.lower() for tok in ("bold", "black", "heavy", "semibold", "medium")
        )
        if is_bold:
            score += 10

        if sp.page_index == 0:
            score += 15

        if sp.bbox[1] < page_height * 0.55:
            score += 10
        elif sp.bbox[1] > page_height * 0.78 and nearest_detected_dist > 80.0:
            score -= 50

        if not has_percent and nearest_ai_dist > 110.0:
            score -= 40

        if score >= 55 and nearest_ai_dist <= 320.0:
            display_token = "*%" if has_percent else "*"
            candidates.append(
                AsteriskCandidate(
                    span=sp,
                    paired_percent_span=paired_percent_span,
                    score=score,
                    has_percent_symbol=has_percent,
                    display_token=display_token,
                    context_label=nearest_label or "AI Writing Overview",
                )
            )

    if not candidates:
        # Provide helpful distinction if the report already displays a numeric percentage.
        if re.search(r"\b\d{1,3}\s*%\s*detected\s+as\s+ai", lower_text):
            raise ReportValidationError(
                "No asterisk (*) AI indicator was found. This report appears to already "
                "display a numeric AI percentage."
            )
        raise ReportValidationError(
            "Could not safely identify the Turnitin AI percentage asterisk field in this PDF. "
            "To avoid altering unrelated text or footnotes, no document was generated."
        )

    candidates.sort(key=lambda c: (-c.score, c.span.page_index, c.span.bbox[1]))
    return candidates[0]


def _find_line_alignment_hint(
    doc: fitz.Document, candidate: AsteriskCandidate
) -> tuple[bool, float]:
    """Detect whether the KPI percentage is horizontally centered above a label below it."""
    sp = candidate.span
    page = doc[sp.page_index]
    target_cx = (sp.bbox[0] + sp.bbox[2]) / 2.0
    if candidate.paired_percent_span is not None:
        target_cx = (sp.bbox[0] + candidate.paired_percent_span.bbox[2]) / 2.0

    text_dict = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
    for block in text_dict.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            lb = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            line_text = "".join(s.get("text", "") for s in line.get("spans", [])).lower()
            if "detected as ai" in line_text or "ai-generated" in line_text:
                vertical_gap = lb[1] - sp.bbox[3]
                if 0.0 <= vertical_gap <= 45.0:
                    label_cx = (lb[0] + lb[2]) / 2.0
                    if abs(label_cx - target_cx) <= 14.0 and abs(lb[0] - sp.bbox[0]) > 6.0:
                        return True, label_cx
    return False, sp.origin[0]


def _collect_same_line_following_spans(
    doc: fitz.Document, candidate: AsteriskCandidate
) -> list[SpanInfo]:
    """Return spans on the same visual line positioned to the right of the candidate."""
    sp = candidate.span
    anchor_x1 = (
        candidate.paired_percent_span.bbox[2]
        if candidate.paired_percent_span is not None
        else sp.bbox[2]
    )
    page = doc[sp.page_index]
    text_dict = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
    following: list[SpanInfo] = []

    for b_idx, block in enumerate(text_dict.get("blocks", [])):
        if block.get("type", 0) != 0:
            continue
        for l_idx, line in enumerate(block.get("lines", [])):
            lb = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            # Match spans on the same horizontal row (vertical bounding-box overlap).
            overlap_y = min(lb[3], sp.bbox[3]) - max(lb[1], sp.bbox[1])
            if overlap_y <= 0.0:
                continue
            raw_spans = line.get("spans", [])
            line_text = "".join(s.get("text", "") for s in raw_spans)
            for s_idx, raw_sp in enumerate(raw_spans):
                sb = tuple(raw_sp.get("bbox", (0.0, 0.0, 0.0, 0.0)))
                if sb[0] >= anchor_x1 - 1.0:
                    if (
                        b_idx == sp.block_index
                        and l_idx == sp.line_index
                        and s_idx == sp.span_index
                    ):
                        continue
                    if (
                        candidate.paired_percent_span is not None
                        and b_idx == candidate.paired_percent_span.block_index
                        and l_idx == candidate.paired_percent_span.line_index
                        and s_idx == candidate.paired_percent_span.span_index
                    ):
                        continue
                    following.append(
                        SpanInfo(
                            page_index=sp.page_index,
                            block_index=b_idx,
                            line_index=l_idx,
                            span_index=s_idx,
                            text=raw_sp.get("text", ""),
                            bbox=sb,
                            origin=tuple(raw_sp.get("origin", (0.0, 0.0))),
                            size=float(raw_sp.get("size", 11.0)),
                            font=str(raw_sp.get("font", "")),
                            flags=int(raw_sp.get("flags", 0)),
                            color=int(raw_sp.get("color", 0)),
                            line_text=line_text,
                            line_bbox=tuple(lb),
                        )
                    )

    following.sort(key=lambda item: item.bbox[0])
    return following


def _add_simulation_disclaimer(page: fitz.Page) -> None:
    """Place a visible but unobtrusive simulation disclaimer in a clear page margin."""
    page_rect = page.rect
    page_w = page_rect.width
    page_h = page_rect.height

    font = fitz.Font("helv")
    font_size = 7.5
    text_w = font.text_length(DISCLAIMER_TEXT, fontsize=font_size)
    pad_x = 10.0
    pad_y = 4.0
    box_w = text_w + pad_x * 2
    box_h = font_size + pad_y * 2

    # Collect existing text bounding boxes to avoid overlapping page headers/footers.
    existing_rects = [
        fitz.Rect(w[0], w[1], w[2], w[3]) for w in page.get_text("words")
    ]

    # Candidate positions: top-center, top-right, bottom-center, bottom-right.
    positions = [
        fitz.Rect((page_w - box_w) / 2.0, 10.0, (page_w + box_w) / 2.0, 10.0 + box_h),
        fitz.Rect(page_w - box_w - 24.0, 10.0, page_w - 24.0, 10.0 + box_h),
        fitz.Rect(
            (page_w - box_w) / 2.0,
            page_h - 10.0 - box_h,
            (page_w + box_w) / 2.0,
            page_h - 10.0,
        ),
        fitz.Rect(
            page_w - box_w - 24.0,
            page_h - 10.0 - box_h,
            page_w - 24.0,
            page_h - 10.0,
        ),
    ]

    chosen_rect = positions[2]  # Safe bottom-center fallback
    for pos in positions:
        padded_check = fitz.Rect(pos.x0 - 4, pos.y0 - 2, pos.x1 + 4, pos.y1 + 2)
        if not any(padded_check.intersects(r) for r in existing_rects):
            chosen_rect = pos
            break

    shape = page.new_shape()
    shape.draw_rect(chosen_rect, radius=0.18)
    shape.finish(
        color=(0.78, 0.82, 0.87),
        fill=(0.965, 0.973, 0.984),
        width=0.6,
    )
    shape.commit()

    baseline_y = chosen_rect.y1 - pad_y - 1.0
    tw = fitz.TextWriter(page.rect)
    tw.append(fitz.Point(chosen_rect.x0 + pad_x, baseline_y), DISCLAIMER_TEXT, font=font, fontsize=font_size)
    tw.write_text(page, color=(0.35, 0.40, 0.48))


def apply_simulated_percentage(pdf_bytes: bytes, percentage: int) -> bytes:
    """Replace the detected AI asterisk indicator with the chosen percentage (0-19)."""
    if not (MIN_PERCENTAGE <= percentage <= MAX_PERCENTAGE):
        raise ReportValidationError(
            f"Percentage must be an integer between {MIN_PERCENTAGE} and {MAX_PERCENTAGE}."
        )

    doc = _open_pdf_safely(pdf_bytes)
    try:
        candidate = _find_target_asterisk(doc)
        sp = candidate.span
        page = doc[sp.page_index]

        font_name = _choose_standard_font(sp.font, sp.flags)
        font_size = sp.size
        text_color = _int_color_to_rgb(sp.color)

        # Case A: Entire line/phrase inside one span, e.g. "*% detected as AI".
        if ASTERISK_PERCENT_RE.search(sp.text) and sp.text.strip() not in ("*%", "* %"):
            replacement_text = ASTERISK_PERCENT_RE.sub(f"{percentage}%", sp.text, count=1)
            redact_rect = fitz.Rect(sp.bbox)
            page.add_redact_annot(redact_rect, fill=False)
            page.apply_redactions(
                images=getattr(fitz, "PDF_REDACT_IMAGE_NONE", 0),
                graphics=getattr(fitz, "PDF_REDACT_LINE_ART_NONE", 0),
            )
            page.insert_text(
                fitz.Point(sp.origin[0], sp.origin[1]),
                replacement_text,
                fontname=font_name,
                fontsize=font_size,
                color=text_color,
            )
        else:
            # Case B: Isolated "*%" or "*" + "%" span or standalone "*" KPI span.
            if candidate.paired_percent_span is not None:
                p_sp = candidate.paired_percent_span
                rest_after_pct = p_sp.text.lstrip()[1:]  # Anything after '%'
                replacement_text = f"{percentage}%{rest_after_pct}"
                redact_rect = fitz.Rect(sp.bbox) | fitz.Rect(p_sp.bbox)
            elif ASTERISK_PERCENT_RE.search(sp.text):
                replacement_text = ASTERISK_PERCENT_RE.sub(f"{percentage}%", sp.text, count=1)
                redact_rect = fitz.Rect(sp.bbox)
            else:
                replacement_text = f"{percentage}%"
                redact_rect = fitz.Rect(sp.bbox)

            is_centered, center_x = _find_line_alignment_hint(doc, candidate)
            new_width = fitz.get_text_length(
                replacement_text, fontname=font_name, fontsize=font_size
            )
            insert_x = (center_x - new_width / 2.0) if is_centered else sp.origin[0]

            following_spans = _collect_same_line_following_spans(doc, candidate)
            shifted_spans: list[tuple[SpanInfo, float]] = []
            if following_spans:
                first_next = following_spans[0]
                min_gap = max(8.0, font_size * 0.28)
                needed_right = insert_x + new_width + min_gap
                if needed_right > first_next.bbox[0]:
                    shift_dx = needed_right - first_next.bbox[0]
                    # Only shift short right-hand labels if it stays well inside the page.
                    max_x1 = max(fs.bbox[2] for fs in following_spans)
                    if max_x1 + shift_dx < page.rect.width - 24.0:
                        for fs in following_spans:
                            shifted_spans.append((fs, shift_dx))
                            page.add_redact_annot(fitz.Rect(fs.bbox), fill=False)
                    else:
                        # Fallback: slightly tighten font size to avoid overlap.
                        available = max(12.0, first_next.bbox[0] - insert_x - 3.0)
                        scale = max(0.75, available / max(new_width, 1.0))
                        font_size = font_size * scale

            page.add_redact_annot(redact_rect, fill=False)
            page.apply_redactions(
                images=getattr(fitz, "PDF_REDACT_IMAGE_NONE", 0),
                graphics=getattr(fitz, "PDF_REDACT_LINE_ART_NONE", 0),
            )

            page.insert_text(
                fitz.Point(insert_x, sp.origin[1]),
                replacement_text,
                fontname=font_name,
                fontsize=font_size,
                color=text_color,
            )

            for fs, dx in shifted_spans:
                page.insert_text(
                    fitz.Point(fs.origin[0] + dx, fs.origin[1]),
                    fs.text,
                    fontname=_choose_standard_font(fs.font, fs.flags),
                    fontsize=fs.size,
                    color=_int_color_to_rgb(fs.color),
                )

        # Add the visible, unobtrusive simulation disclaimer on Page 1 (and modified page).
        disclaimer_pages = {0, sp.page_index}
        for p_idx in sorted(disclaimer_pages):
            _add_simulation_disclaimer(doc[p_idx])

        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


def _build_sample_turnitin_pdf() -> bytes:
    """Create a realistic synthetic Turnitin-style AI report PDF with '*%' in memory."""
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)

    # Header bar
    page.draw_rect(fitz.Rect(42, 36, 570, 80), color=None, fill=(0.96, 0.97, 0.99))
    page.insert_text(
        fitz.Point(56, 56),
        "turnitin",
        fontname="hebo",
        fontsize=15,
        color=(0.11, 0.30, 0.65),
    )
    page.insert_text(
        fitz.Point(132, 55),
        "Page 1 of 1 - AI Writing Overview",
        fontname="helv",
        fontsize=10,
        color=(0.28, 0.33, 0.41),
    )
    page.insert_text(
        fitz.Point(56, 72),
        "Submission ID trn:oid:::1:3049281745  |  Sample Demonstration Document",
        fontname="helv",
        fontsize=8.5,
        color=(0.45, 0.50, 0.58),
    )

    # Document title & metadata
    page.insert_text(
        fitz.Point(42, 118),
        "Evaluating Cloud Security Architectures in Distributed Systems",
        fontname="hebo",
        fontsize=14,
        color=(0.10, 0.13, 0.18),
    )
    page.insert_text(
        fitz.Point(42, 138),
        "Sample Student Paper  \u2022  Submitted Nov 2026  \u2022  1,840 Words  \u2022  10,920 Characters",
        fontname="helv",
        fontsize=9.5,
        color=(0.40, 0.45, 0.53),
    )

    # AI Writing Overview card
    card_rect = fitz.Rect(42, 162, 570, 305)
    shape = page.new_shape()
    shape.draw_rect(card_rect, radius=0.04)
    shape.finish(color=(0.82, 0.86, 0.93), fill=(0.975, 0.984, 0.998), width=0.9)
    shape.commit()

    page.insert_text(
        fitz.Point(60, 190),
        "How much of this submission has been generated by AI?",
        fontname="hebo",
        fontsize=11.5,
        color=(0.12, 0.16, 0.23),
    )

    # Primary asterisk AI indicator
    page.insert_text(
        fitz.Point(60, 238),
        "*%",
        fontname="hebo",
        fontsize=30,
        color=(0.12, 0.35, 0.78),
    )
    page.insert_text(
        fitz.Point(122, 232),
        "detected as AI",
        fontname="hebo",
        fontsize=14,
        color=(0.15, 0.19, 0.27),
    )
    page.insert_text(
        fitz.Point(60, 266),
        "Caution: Review required.",
        fontname="hebo",
        fontsize=9.5,
        color=(0.24, 0.29, 0.38),
    )
    page.insert_text(
        fitz.Point(60, 282),
        "It is essential to understand the limitations of AI detection before making academic decisions.",
        fontname="helv",
        fontsize=9,
        color=(0.35, 0.40, 0.49),
    )

    # Sample body text with an unrelated asterisk
    page.insert_text(
        fitz.Point(42, 344),
        "1. Introduction",
        fontname="hebo",
        fontsize=11.5,
        color=(0.12, 0.16, 0.23),
    )
    body_lines = [
        "Modern distributed architectures rely on zero-trust identity verification and",
        "cryptographic attestation* across service boundaries. Ensuring document integrity",
        "requires verifying provenance rather than relying solely on visual PDF indicators.",
    ]
    y_cursor = 366
    for line in body_lines:
        page.insert_text(
            fitz.Point(42, y_cursor),
            line,
            fontname="helv",
            fontsize=10.5,
            color=(0.20, 0.24, 0.31),
        )
        y_cursor += 16

    # Footnotes at bottom (must NOT be modified!)
    page.draw_line(fitz.Point(42, 706), fitz.Point(570, 706), color=(0.86, 0.88, 0.91), width=0.7)
    page.insert_text(
        fitz.Point(42, 724),
        "* Percentages between 1% and 19% are displayed with an asterisk (*) to reduce false positives.",
        fontname="helv",
        fontsize=8.2,
        color=(0.45, 0.50, 0.58),
    )
    page.insert_text(
        fitz.Point(42, 738),
        "* Synthetic sample report created solely for demonstrating PDF layout modification.",
        fontname="helv",
        fontsize=8.2,
        color=(0.45, 0.50, 0.58),
    )

    try:
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


@app.route("/", methods=["GET"])
def index():
    """Render the main demonstration web interface."""
    return render_template("index.html")


@app.route("/health", methods=["GET"])
def health():
    """Lightweight health check endpoint for Render."""
    return jsonify({"status": "ok"}), 200


@app.route("/api/inspect", methods=["POST"])
def inspect_pdf():
    """Validate an uploaded PDF and verify that a Turnitin AI asterisk field exists."""
    try:
        safe_name, pdf_bytes = _validate_pdf_upload(request.files.get("file"))
        doc = _open_pdf_safely(pdf_bytes)
        try:
            candidate = _find_target_asterisk(doc)
            page_count = len(doc)
        finally:
            doc.close()

        return jsonify(
            {
                "valid": True,
                "filename": safe_name,
                "file_size": len(pdf_bytes),
                "page_count": page_count,
                "detected_indicator": candidate.display_token,
                "detected_page": candidate.span.page_index + 1,
                "context": candidate.context_label,
            }
        )
    except ReportValidationError as exc:
        return jsonify({"valid": False, "error": str(exc)}), 400
    except Exception:
        return (
            jsonify(
                {
                    "valid": False,
                    "error": "An unexpected error occurred while inspecting the PDF.",
                }
            ),
            500,
        )


@app.route("/api/generate", methods=["POST"])
def generate_pdf():
    """Process uploaded PDF in memory and return a modified demonstration PDF."""
    try:
        safe_name, pdf_bytes = _validate_pdf_upload(request.files.get("file"))

        raw_pct = request.form.get("percentage", "").strip()
        if not raw_pct or not re.fullmatch(r"\d{1,2}", raw_pct):
            raise ReportValidationError("Please choose a whole percentage between 0 and 19.")

        percentage = int(raw_pct)
        if not (MIN_PERCENTAGE <= percentage <= MAX_PERCENTAGE):
            raise ReportValidationError("Percentage must be between 0% and 19%.")

        modified_bytes = apply_simulated_percentage(pdf_bytes, percentage)

        base_name = os.path.splitext(safe_name)[0]
        download_name = f"{base_name}_simulated_{percentage}pct_demo.pdf"

        return send_file(
            io.BytesIO(modified_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=download_name,
        )
    except ReportValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        return (
            jsonify(
                {
                    "error": "Unable to process this PDF safely. Please try another report."
                }
            ),
            500,
        )


@app.route("/api/sample-report", methods=["GET"])
def download_sample_report():
    """Return an in-memory synthetic Turnitin-style sample PDF for testing."""
    sample_bytes = _build_sample_turnitin_pdf()
    return send_file(
        io.BytesIO(sample_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name="sample_turnitin_ai_report_asterisk.pdf",
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
