"""Build Telegram-ready MONK STORE banners from the approved square logo."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "app" / "assets"
LOGO = ASSETS / "monk-store-logo.png"
LIME = "#9CFF00"
WHITE = "#F6F8F3"
MUTED = "#A7ADA3"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    names = [
        "arialbd.ttf" if bold else "arial.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
    ]
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def banner(filename: str, eyebrow: str, title: str, subtitle: str) -> None:
    canvas = Image.new("RGB", (1280, 720), "#050505")
    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((680, 10, 1340, 670), fill=(140, 255, 0, 85))
    canvas = Image.alpha_composite(
        canvas.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(90))
    )
    draw = ImageDraw.Draw(canvas)
    for offset in range(-300, 1100, 90):
        draw.line((offset, 720, offset + 500, 0), fill=(156, 255, 0, 15), width=2)
    draw.rounded_rectangle(
        (58, 58, 1222, 662), radius=34, fill=(12, 14, 12, 238), outline=(156, 255, 0, 75), width=2
    )

    logo = Image.open(LOGO).convert("RGB").resize((430, 430), Image.Resampling.LANCZOS)
    mask = Image.new("L", logo.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 430, 430), radius=42, fill=255)
    canvas.paste(logo, (760, 145), mask)

    draw = ImageDraw.Draw(canvas)
    draw.text((110, 145), eyebrow.upper(), font=font(25, True), fill=LIME)
    draw.text((110, 210), title, font=font(64, True), fill=WHITE)
    draw.multiline_text((110, 390), subtitle, font=font(30), fill=MUTED, spacing=12)
    draw.rounded_rectangle((110, 535, 505, 595), radius=18, fill=LIME)
    draw.text((142, 550), "PREMIUM  •  SECURE  •  FAST", font=font(21, True), fill="#071000")
    canvas.convert("RGB").save(ASSETS / filename, quality=94, optimize=True)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    specs = [
        (
            "welcome-banner.jpg",
            "Digital marketplace",
            "MONK STORE",
            "Premium digital products\nDelivered securely on Telegram",
        ),
        (
            "store-banner.jpg",
            "Browse the collection",
            "SHOP",
            "Best sellers • New arrivals\nInstant-delivery inventory",
        ),
        (
            "payment-banner.jpg",
            "Protected checkout",
            "PAYMENT",
            "Exact amounts • Chain validation\nConfirmation before delivery",
        ),
        (
            "order-completed-banner.jpg",
            "Verified and delivered",
            "ORDER COMPLETE",
            "Your secure purchase is ready\nThank you for choosing MONK STORE",
        ),
        (
            "admin-dashboard-banner.jpg",
            "Authorized access",
            "ADMIN",
            "Orders • Inventory • Support\nAudited store operations",
        ),
        (
            "product-placeholder.jpg",
            "Premium catalog",
            "DIGITAL PRODUCT",
            "Secure fulfillment\nFast delivery after confirmation",
        ),
    ]
    for spec in specs:
        banner(*spec)


if __name__ == "__main__":
    main()
