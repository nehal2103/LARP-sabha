import io
import os
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image as PILImage

dataset_path = r"D:\panda-hack\human"
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")

wb = Workbook()
ws = wb.active
ws.title = "Image Dataset"

ws.append(["Image", "Filename", "Label"])

row = 2

for filename in sorted(os.listdir(dataset_path)):
    filepath = os.path.join(dataset_path, filename)
    if not os.path.isfile(filepath) or not filename.lower().endswith(IMAGE_EXTS):
        continue

    try:
        with PILImage.open(filepath) as img:
            img = img.convert("RGB")
            img.thumbnail((100, 100))
            buf = io.BytesIO()
            img.save(buf, format="JPEG")
            buf.seek(0)

        excel_img = ExcelImage(buf)
        excel_img.width = 100
        excel_img.height = 100

        ws.add_image(excel_img, f"A{row}")
        ws.cell(row, 2, filename)
        ws.cell(row, 3, "human")

        ws.row_dimensions[row].height = 80
        row += 1
    except Exception as e:
        print(filename, e)

ws.column_dimensions["A"].width = 18
ws.column_dimensions["B"].width = 25
ws.column_dimensions["C"].width = 20

wb.save("image_dataset.csv")
print(f"Saved {row - 2} images to image_dataset.xlsx")
