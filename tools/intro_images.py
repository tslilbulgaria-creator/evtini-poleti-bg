"""Images for the 'who we are' posts on both Facebook pages."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from images import BLUE, NAVY, SOFT, WHITE, YEL, background, fit, font, plane  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
W = H = 1080


def bullets(d, items, y, color=WHITE, dot=YEL):
    for t in items:
        d.ellipse([150, y - 11, 172, y + 11], fill=dot)
        d.text((200, y), t, font=fit(d, t, 800, 44, "SemiBold", 30), fill=color, anchor="lm")
        y += 86


def flights():
    im = background(W, H)
    d = ImageDraw.Draw(im)
    # dotted flight path with plane
    for i, x in enumerate(range(120, 930, 34)):
        y = 250 - int(110 * (1 - ((x - 525) / 405) ** 2))
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=SOFT)
    plane(d, 945, 240, 58, 25)
    d.text((W / 2, 340), "ЕВТИНИ ПОЛЕТИ БГ", font=fit(d, "ЕВТИНИ ПОЛЕТИ БГ", 900, 92), fill=WHITE, anchor="mm")
    d.text((W / 2, 440), "Ние търсим. Вие летите.", font=font(58, "Bold"), fill=YEL, anchor="mm")
    bullets(d, ["Хиляди цени проверени всеки ден",
                "От София, Варна, Бургас и Пловдив",
                "Кратки почивки от 2 до 4 дни",
                "Безплатно, без абонамент"], 590)
    d.rounded_rectangle([190, 950, 890, 1020], radius=35, fill=YEL)
    d.text((W / 2, 985), "t.me/evtini_poleti_bg", font=font(40), fill=NAVY, anchor="mm")
    return im


def deals():
    im = Image.new("RGB", (W, H), (255, 247, 240))
    d = ImageDraw.Draw(im)
    ORANGE, DARK = (255, 98, 40), (40, 30, 60)
    d.rectangle([0, 0, W, 430], fill=ORANGE)
    logo = Image.open(ROOT / "media" / "deals_logo.png").convert("RGBA").resize((220, 220))
    mask = Image.new("L", (220, 220), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, 219, 219], radius=48, fill=255)
    im.paste(logo, (W // 2 - 110, 50), mask)
    d.text((W / 2, 340), "ЕВТИНИ ОФЕРТИ БГ", font=fit(d, "ЕВТИНИ ОФЕРТИ БГ", 900, 88), fill=WHITE, anchor="mm")
    d.text((W / 2, 500), "Само истински намаления", font=font(56, "Bold"), fill=ORANGE, anchor="mm")
    bullets(d, ["Поне 40% отстъпка, иначе не е тук",
                "Хиляди продукти проверени всеки ден",
                "Мода, техника, парфюми, дом",
                "Същата цена като в магазина"], 610, color=DARK, dot=ORANGE)
    d.rounded_rectangle([190, 950, 890, 1020], radius=35, fill=DARK)
    d.text((W / 2, 985), "t.me/evtini_oferti_bg", font=font(40), fill=WHITE, anchor="mm")
    return im


if __name__ == "__main__":
    flights().save(ROOT / "media" / "intro_flights.jpg", quality=92)
    deals().save(ROOT / "media" / "intro_deals.jpg", quality=92)
    print("ok")
