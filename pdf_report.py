"""Mock-test PDF generator for /testseries.

Renders a quiz (question_set document from MongoDB) as a printable PDF
mock test with questions on the body pages and an answer key at the end.

Hindi/Devanagari support is provided by Noto Sans + Noto Sans Devanagari
TTF fonts shipped under assets/fonts/.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Dict, List, Optional

from fpdf import FPDF

FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")

FONT_REGULAR = os.path.join(FONT_DIR, "NotoSans-Regular.ttf")
FONT_BOLD = os.path.join(FONT_DIR, "NotoSans-Bold.ttf")
FONT_DEVA_REGULAR = os.path.join(FONT_DIR, "NotoSansDevanagari-Regular.ttf")
FONT_DEVA_BOLD = os.path.join(FONT_DIR, "NotoSansDevanagari-Bold.ttf")

OPTION_LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]+")


def _strip_html(text: Optional[str]) -> str:
    """Remove HTML tags / collapse whitespace, keep newlines."""
    if not text:
        return ""
    text = _TAG_RE.sub("", str(text))
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
    lines = [_WS_RE.sub(" ", ln).strip() for ln in text.splitlines()]
    return "\n".join([ln for ln in lines if ln])


class MockTestPDF(FPDF):
    def __init__(self, quiz_name: str, quiz_id: str, channel: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.quiz_name = quiz_name
        self.quiz_id = quiz_id
        self.channel = channel
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(left=14, top=14, right=14)

        # Register Latin + Devanagari fonts so we can mix Hindi/English freely.
        self.add_font("Noto", "", FONT_REGULAR)
        self.add_font("Noto", "B", FONT_BOLD)
        self.add_font("NotoDeva", "", FONT_DEVA_REGULAR)
        self.add_font("NotoDeva", "B", FONT_DEVA_BOLD)
        self.set_fallback_fonts(["NotoDeva"])

    def header(self):
        if self.page_no() == 1:
            return
        self.set_font("Noto", "B", 9)
        self.set_text_color(90, 90, 90)
        self.cell(0, 6, self.quiz_name[:80], align="L")
        self.set_x(-50)
        self.cell(0, 6, self.channel, align="R")
        self.ln(8)
        self.set_draw_color(220, 220, 220)
        self.line(14, self.get_y(), 196, self.get_y())
        self.ln(2)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-12)
        self.set_font("Noto", "", 8)
        self.set_text_color(140, 140, 140)
        self.cell(
            0,
            6,
            f"{self.quiz_name}  •  Page {self.page_no()}  •  {self.channel}",
            align="C",
        )
        self.set_text_color(0, 0, 0)


def _write_cover(pdf: MockTestPDF, total_q: int, neg: float) -> None:
    pdf.add_page()

    # Big banner
    pdf.set_fill_color(20, 90, 180)
    pdf.rect(0, 0, 210, 55, style="F")

    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(14, 14)
    pdf.set_font("Noto", "B", 22)
    pdf.multi_cell(180, 10, "MOCK TEST", align="L")

    pdf.set_xy(14, 28)
    pdf.set_font("Noto", "", 12)
    pdf.multi_cell(180, 7, pdf.quiz_name, align="L")

    # Meta strip
    pdf.set_text_color(0, 0, 0)
    pdf.set_y(62)
    pdf.set_font("Noto", "", 11)

    when = datetime.now().strftime("%d %b %Y, %I:%M %p")
    plus = "+1"
    minus = f"-{neg:g}" if neg else "-0"
    meta = f"Quiz ID: {pdf.quiz_id}    |    Questions: {total_q}    |    Marking: {plus} / {minus}    |    {when}"
    pdf.multi_cell(180, 7, meta)
    pdf.ln(3)

    # Instructions box
    pdf.set_fill_color(255, 247, 220)
    pdf.set_draw_color(230, 200, 100)
    box_y = pdf.get_y()
    pdf.rect(14, box_y, 182, 46, style="DF")

    pdf.set_xy(18, box_y + 3)
    pdf.set_font("Noto", "B", 12)
    pdf.cell(170, 6, "Instructions")
    pdf.ln(7)
    pdf.set_x(18)
    pdf.set_font("Noto", "", 10)
    pdf.multi_cell(
        174,
        5.5,
        f"1. This mock test contains {total_q} multiple-choice questions.\n"
        f"2. Each correct answer carries +1 mark; wrong answers: -{neg:g}.\n"
        "3. Choose the most appropriate option for each question.\n"
        "4. The full answer key with explanations is provided at the end.\n"
        f"5. Share & subscribe: {pdf.channel}",
    )

    pdf.ln(4)
    pdf.set_font("Noto", "", 9)
    pdf.set_text_color(110, 110, 110)
    pdf.cell(0, 5, "Prepared by QuizBot  •  Good luck!", align="C")
    pdf.set_text_color(0, 0, 0)


def _write_questions(pdf: MockTestPDF, questions: List[Dict]) -> None:
    pdf.add_page()
    pdf.set_font("Noto", "B", 13)
    pdf.cell(0, 8, "Questions")
    pdf.ln(10)

    for idx, q in enumerate(questions, start=1):
        q_text = _strip_html(q.get("question") or "")
        opts = [_strip_html(o) for o in (q.get("options") or [])]

        # Need approximate space — break to new page if not enough
        needed = 10 + 6 * max(1, len(q_text) // 80) + 7 * len(opts)
        if pdf.get_y() + needed > 277:
            pdf.add_page()

        pdf.set_font("Noto", "B", 11)
        pdf.set_text_color(20, 90, 180)
        pdf.cell(12, 7, f"Q{idx}.")
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Noto", "", 11)
        pdf.multi_cell(170, 6, q_text or "(no question text)")
        pdf.ln(1)

        for i, opt in enumerate(opts):
            letter = OPTION_LETTERS[i] if i < len(OPTION_LETTERS) else str(i + 1)
            pdf.set_x(20)
            pdf.set_font("Noto", "B", 10)
            pdf.cell(7, 6, f"{letter})")
            pdf.set_font("Noto", "", 10)
            pdf.multi_cell(170, 6, opt or "")
        pdf.ln(3)


def _write_answer_key(pdf: MockTestPDF, questions: List[Dict]) -> None:
    pdf.add_page()
    pdf.set_fill_color(20, 90, 180)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Noto", "B", 14)
    pdf.cell(0, 10, "  Answer Key", fill=True)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(14)

    # Compact 5-column answer grid
    pdf.set_font("Noto", "", 11)
    col_w = 36
    row_h = 8
    cols = 5
    for i, q in enumerate(questions):
        ci = q.get("correct_option_id")
        try:
            letter = OPTION_LETTERS[int(ci)]
        except (TypeError, ValueError, IndexError):
            letter = "?"
        col = i % cols
        if col == 0 and i > 0:
            pdf.ln(row_h)
        if pdf.get_y() + row_h > 275:
            pdf.add_page()
            pdf.set_font("Noto", "", 11)
        pdf.set_x(14 + col * col_w)
        pdf.cell(col_w, row_h, f"Q{i + 1}.  {letter}", border=0)
    pdf.ln(row_h + 4)

    # Detailed explanations (only if any explanation exists)
    has_exp = any(_strip_html(q.get("explanation")) for q in questions)
    if not has_exp:
        return

    pdf.add_page()
    pdf.set_fill_color(20, 90, 180)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Noto", "B", 14)
    pdf.cell(0, 10, "  Solutions", fill=True)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(14)

    for idx, q in enumerate(questions, start=1):
        exp = _strip_html(q.get("explanation"))
        if not exp:
            continue

        ci = q.get("correct_option_id")
        opts = [_strip_html(o) for o in (q.get("options") or [])]
        try:
            ans_text = opts[int(ci)]
            ans_letter = OPTION_LETTERS[int(ci)]
        except (TypeError, ValueError, IndexError):
            ans_text = ""
            ans_letter = "?"

        if pdf.get_y() + 30 > 275:
            pdf.add_page()

        pdf.set_font("Noto", "B", 11)
        pdf.set_text_color(20, 90, 180)
        pdf.multi_cell(182, 6, f"Q{idx}.  Answer: {ans_letter}) {ans_text}")
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Noto", "", 10)
        pdf.set_fill_color(255, 247, 220)
        pdf.multi_cell(182, 5.5, exp, fill=True)
        pdf.ln(3)


def generate_mock_test_pdf(
    quiz: Dict,
    output_path: str,
    channel: str = "@Edit_Zonne",
) -> str:
    """Render `quiz` to a PDF at `output_path`. Returns the path."""
    quiz_name = (quiz.get("quiz_name") or "Mock Test").strip() or "Mock Test"
    quiz_id = quiz.get("question_set_id") or quiz.get("quiz_id") or "QUIZ"
    questions = quiz.get("questions") or []
    neg = quiz.get("negative_marking") or quiz.get("negative_marks") or 0

    try:
        neg = float(neg)
    except (TypeError, ValueError):
        neg = 0.0

    pdf = MockTestPDF(quiz_name=quiz_name, quiz_id=quiz_id, channel=channel)
    _write_cover(pdf, total_q=len(questions), neg=neg)
    if questions:
        _write_questions(pdf, questions)
        _write_answer_key(pdf, questions)
    else:
        pdf.add_page()
        pdf.set_font("Noto", "", 12)
        pdf.cell(0, 10, "This quiz has no questions.")

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    pdf.output(output_path)
    return output_path
