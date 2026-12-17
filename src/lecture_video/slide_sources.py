"""Read slide metadata, speaker notes and images from the same open document."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass
class Page:
    title: str
    width: float
    height: float


class PdfSlides:
    def __init__(self, doc):
        self.doc = doc
        self.pages = []
        for page in doc:
            lines = page.get_text().splitlines()
            title = next((line.strip() for line in lines if line.strip()), "")
            self.pages.append(Page(title, page.rect.width, page.rect.height))

    def export(self, index, path):
        self.doc[index].get_pixmap(dpi=144, alpha=False).save(path)


class PowerPointSlides:
    def __init__(self, presentation):
        self.presentation = presentation
        setup = presentation.PageSetup
        width, height = setup.SlideWidth, setup.SlideHeight
        self.pages = []
        for slide in presentation.Slides:
            title = slide.Shapes.Title.TextFrame.TextRange.Text if slide.Shapes.HasTitle else ""
            self.pages.append(Page(title.strip(), width, height))

    def notes(self, index):
        slide = self.presentation.Slides.Item(index + 1)
        for shape in slide.NotesPage.Shapes.Placeholders:
            if shape.PlaceholderFormat.Type == 2:  # ppPlaceholderBody
                return shape.TextFrame.TextRange.Text
        return ""

    def export(self, index, path):
        page = self.pages[index]
        self.presentation.Slides.Item(index + 1).Export(
            str(path.resolve()), "PNG", round(2 * page.width), round(2 * page.height)
        )


@contextmanager
def open_powerpoint():
    try:
        import win32com.client
    except ImportError as exc:
        raise ValueError("PowerPoint入力にはWindows版PowerPointとpywin32が必要です") from exc
    app = win32com.client.DispatchEx("PowerPoint.Application")
    # PowerPoint can reuse a running instance. Close only presentations we opened.
    was_empty = not app.Visible and app.Presentations.Count == 0
    try:
        yield app
    finally:
        if was_empty and app.Presentations.Count == 0:
            app.Quit()


@contextmanager
def open_slides(path: Path, app):
    if path.suffix.lower() == ".pdf":
        with pymupdf.open(path) as doc:
            yield PdfSlides(doc)
    else:
        existing = [p for p in app.Presentations if Path(p.FullName) == path.resolve()]
        security = app.AutomationSecurity
        try:
            app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            presentation = app.Presentations.Open(str(path.resolve()), True, False, False)
        finally:
            app.AutomationSecurity = security
        try:
            yield PowerPointSlides(presentation)
        finally:
            if presentation not in existing:
                presentation.Close()
