import io, json
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from PIL import Image, ImageDraw
from django.conf import settings
from . import storage
from .image_budget import bounded_image_decode


def pdf_report(run):
    output = io.BytesIO()
    styles = getSampleStyleSheet()
    story = []

    def p(text, style="BodyText"):
        story.append(Paragraph(escape(str(text)), styles[style]))
        story.append(Spacer(1, 9))

    pixel_analysis = run.algorithm_id.startswith("image-")
    p(f"{settings.PROJECT_NAME} · Image analysis report", "Title")
    p(
        "Not for diagnostic use. Pixel-derived saturation, darkness and contrast measurements."
        if pixel_analysis
        else "Not for diagnostic use. Legacy synthetic simulation metrics."
    )
    for key, value in [
        ("Case", run.scan.case.alias),
        ("Scan", run.scan.name),
        ("Run ID", run.id),
        ("Algorithm", run.algorithm_id),
        ("Version", run.algorithm_snapshot.get("version", run.algorithm.version)),
        ("Completed", run.completed_at),
        ("Source SHA-256", run.scan.sha256),
        ("Result SHA-256", run.result_sha256),
        ("Upstream MedSync run", run.remote_run_id or "Standalone"),
        ("Parameters", json.dumps(run.parameters)),
    ]:
        p(f"{key}: {value}")
    labels = (
        {
            "quality": "Image contrast index",
            "regions": "Mask components",
            "coverage": "Mask coverage (%)",
        }
        if pixel_analysis
        else {}
    )
    rows = [["Metric", "Value"]] + [
        [labels.get(k, k), f"{v:.4f}"] for k, v in run.metrics.items()
    ]
    table = Table(rows, colWidths=[280, 180])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#147d70")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 18))
    p("Review history", "Heading2")
    for decision in run.decisions.order_by("revision"):
        p(
            f"Revision {decision.revision}: {decision.decision} by {decision.actor.username} at {decision.created_at}. {decision.reason}"
        )
    p("Annotations", "Heading2")
    for annotation in run.scan.annotations.all():
        p(
            f"{annotation.label} (v{annotation.version}): {annotation.notes or 'No note'}; {len(annotation.geometry['points'])} vertices."
        )

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(50, 30, "Synthetic data · Version-specific provenance")
        canvas.drawRightString(560, 30, f"Page {doc.page}")

    SimpleDocTemplate(
        output,
        pagesize=letter,
        rightMargin=50,
        leftMargin=50,
        topMargin=50,
        bottomMargin=50,
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


@bounded_image_decode
def annotated_image(run):
    with Image.open(storage.materialize(run.scan.path)) as source:
        image = source.convert("RGB")
    draw = ImageDraw.Draw(image)
    for annotation in run.scan.annotations.all():
        points = [
            (x * image.width, y * image.height)
            for x, y in annotation.geometry["points"]
        ]
        if annotation.geometry["type"] == "point":
            x, y = points[0]
            draw.ellipse(
                (x - 8, y - 8, x + 8, y + 8), outline=annotation.color, width=3
            )
        elif len(points) > 1:
            draw.line(
                points
                + (
                    [points[0]]
                    if annotation.geometry["type"] in ("polygon", "rectangle")
                    else []
                ),
                fill=annotation.color,
                width=4,
            )
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
