
from pathlib import Path
from pypdf import PdfReader

from app.agents.campaign_analyst import analyze_campaign_brief


PDF_PATH = Path("data/Solvane_HydraVeil_Campaign_Brief.pdf")


def extract_pdf_text(pdf_path: Path) -> str:
    reader = PdfReader(str(pdf_path))
    return "\n".join(
        page.extract_text() or ""
        for page in reader.pages
    )


if __name__ == "__main__":

    brief_text = extract_pdf_text(PDF_PATH)

    print("Extracted characters:", len(brief_text))

    requirements = analyze_campaign_brief(brief_text)

    print("\nCAMPAIGN REQUIREMENTS:")
    print(requirements.model_dump_json(indent=2))
