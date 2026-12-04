''' --[auto-generated, do not modify this block]--
*
* SaltMiner - The open source vulnerability and pen testing management platform
* Copyright (C) 2024-2026 Saltworks Security, LLC
*
* This program is free software: you can redistribute it and/or modify
* it under the terms of the GNU General Public License as published by
* the Free Software Foundation, either version 3 of the License.
*
* This program is distributed in the hope that it will be useful,
* but WITHOUT ANY WARRANTY; without even the implied warranty of
* MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
* GNU General Public License for more details.
*
* You should have received a copy of the GNU General Public License
* along with this program. If not, see <https://www.gnu.org/licenses/>.
*
* ----
'''
# PBI-083: resize_pictures applies the .NET resize arithmetic (ReportProcessor.cs 294-335).

import io
import unittest

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import qn

from Reports.Images import EMU_PER_POINT, resize_pictures
from Reports.Tests.synthetic import png_bytes


def _document_with_pictures():
    document = docx.Document()
    paragraph = document.add_paragraph()
    for width, height, descr in ((2000, 1000, "wide"), (500, 2000, "tall"), (2000, 1000, "StaticImage"),
                                 (100, 50, "small")):
        inline = document.part.new_pic_inline(io.BytesIO(png_bytes(width, height)))
        inline.find(qn("wp:docPr")).set("descr", descr)
        inline.find(qn("wp:docPr")).set("id", str(1000 + len(list(document.element.body.iter(qn("w:drawing"))))))
        run = paragraph.add_run()
        drawing = run._r.makeelement(qn("w:drawing"), {})
        drawing.append(inline)
        run._r.append(drawing)
    return document


def _extents(document):
    out = {}
    for inline in document.element.body.iter(qn("wp:inline")):
        extent = inline.find(qn("wp:extent"))
        out[inline.find(qn("wp:docPr")).get("descr")] = (int(extent.get("cx")), int(extent.get("cy")))
    return out


class Resize(unittest.TestCase):
    def test_caps_ratio_static_exemption_and_setting_override(self):
        # AC-3
        document = _document_with_pictures()
        native = _extents(document)
        self.assertEqual(native["wide"], (2000 * EMU_PER_POINT, 1000 * EMU_PER_POINT))

        count = resize_pictures(document)
        sizes = _extents(document)
        self.assertEqual(count, 2)
        self.assertAlmostEqual(sizes["wide"][0], 216 * EMU_PER_POINT, delta=1)
        self.assertAlmostEqual(sizes["wide"][1], 108 * EMU_PER_POINT, delta=1)
        self.assertAlmostEqual(sizes["tall"][1], 288 * EMU_PER_POINT, delta=1)
        self.assertAlmostEqual(sizes["tall"][0], 72 * EMU_PER_POINT, delta=1)
        self.assertEqual(sizes["StaticImage"], native["StaticImage"])
        self.assertEqual(sizes["small"], native["small"])

        narrow = _document_with_pictures()
        resize_pictures(narrow, max_width_pt=100)
        self.assertAlmostEqual(_extents(narrow)["wide"][0], 100 * EMU_PER_POINT, delta=1)

    def test_the_picture_transform_extent_follows_the_inline_extent(self):
        document = _document_with_pictures()
        resize_pictures(document)
        inline = next(document.element.body.iter(qn("wp:inline")))
        extent = inline.find(qn("wp:extent"))
        ext = next(inline.iter(qn("a:ext")))
        self.assertEqual((ext.get("cx"), ext.get("cy")), (extent.get("cx"), extent.get("cy")))

    def test_extension_list_entries_are_left_alone(self):
        # Word writes `a:extLst/a:ext uri=...` on most pictures; those are not sizes.
        document = _document_with_pictures()
        inline = next(document.element.body.iter(qn("wp:inline")))
        blip = next(inline.iter(qn("a:blip")))
        ext_lst = blip.makeelement(qn("a:extLst"), {})
        entry = ext_lst.makeelement(qn("a:ext"), {"uri": "{28A0092B-C50C-407E-A947-70E740481C1C}"})
        ext_lst.append(entry)
        blip.append(ext_lst)

        resize_pictures(document)

        self.assertEqual(dict(entry.attrib), {"uri": "{28A0092B-C50C-407E-A947-70E740481C1C}"})
        extent = inline.find(qn("wp:extent"))
        xfrm_ext = next(inline.iter(qn("a:xfrm"))).find(qn("a:ext"))
        self.assertEqual((xfrm_ext.get("cx"), xfrm_ext.get("cy")), (extent.get("cx"), extent.get("cy")))

    def test_static_alt_text_is_read_from_the_setting(self):
        document = _document_with_pictures()
        resize_pictures(document, static_alt="wide")
        self.assertEqual(_extents(document)["wide"], (2000 * EMU_PER_POINT, 1000 * EMU_PER_POINT))


# PBI-166: drawn shapes, text boxes and groups keep their template size; only pictures are capped.
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
       'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"')
_WPS_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
_WPG_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"


def _emu(points):
    return int(points * EMU_PER_POINT)


def _anchor(doc_id, name, points_w, points_h, graphic_uri, content):
    cx, cy = _emu(points_w), _emu(points_h)
    return (
        f'<wp:anchor {_NS} distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" '
        f'behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1">'
        f'<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:wrapNone/>'
        f'<wp:docPr id="{doc_id}" name="{name}"/>'
        f'<a:graphic><a:graphicData uri="{graphic_uri}">{content}</a:graphicData></a:graphic>'
        f'</wp:anchor>')


def _shape_xml(points_w, points_h, text_box=False):
    cx, cy = _emu(points_w), _emu(points_h)
    txbx = ('<wps:txbx><w:txbxContent><w:p><w:r><w:t>text</w:t></w:r></w:p></w:txbxContent></wps:txbx>'
            if text_box else "")
    return (f'<wps:wsp><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            f'<a:solidFill><a:srgbClr val="1F3864"/></a:solidFill></wps:spPr>{txbx}</wps:wsp>')


def _group_xml(points_w, points_h):
    cx, cy = _emu(points_w), _emu(points_h)
    return (f'<wpg:wgp><wpg:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="{cx}" cy="{cy}"/></a:xfrm></wpg:grpSpPr>'
            f'{_shape_xml(points_w, points_h)}</wpg:wgp>')


def _drawing_in_new_paragraph(document, element):
    paragraph = document.add_paragraph()
    run = paragraph.add_run()
    drawing = run._r.makeelement(qn("w:drawing"), {})
    drawing.append(element)
    run._r.append(drawing)
    return element


def _frame_sizes(element):
    """The anchor's wp:extent and every a:xfrm/a:ext below it, as (cx, cy) tuples in points."""
    extent = element.find(qn("wp:extent"))
    sizes = [(int(extent.get("cx")), int(extent.get("cy")))]
    for ext in element.xpath(".//a:xfrm/a:ext"):
        sizes.append((int(ext.get("cx")), int(ext.get("cy"))))
    return sizes


class ShapesKeepTheirSize(unittest.TestCase):
    def _assert_kept(self, element, points_w, points_h):
        document_sizes = _frame_sizes(element)
        expected = (_emu(points_w), _emu(points_h))
        self.assertTrue(all(size == expected for size in document_sizes), document_sizes)

    def _run(self, points_w, points_h, uri, content, doc_id=2001):
        document = docx.Document()
        element = _drawing_in_new_paragraph(
            document, parse_xml(_anchor(doc_id, "Shape", points_w, points_h, uri, content)))
        count = resize_pictures(document, 216, 288, "StaticImage")
        return element, count

    def test_full_page_shape_is_kept(self):
        # AC-1, AC-4
        element, count = self._run(612, 792, _WPS_URI, _shape_xml(612, 792))
        self.assertEqual(count, 0)
        self._assert_kept(element, 612, 792)

    def test_full_height_side_bar_is_kept(self):
        # AC-1, AC-4
        element, count = self._run(40, 792, _WPS_URI, _shape_xml(40, 792))
        self.assertEqual(count, 0)
        self._assert_kept(element, 40, 792)

    def test_text_box_is_kept(self):
        # AC-1, AC-4
        element, count = self._run(400, 60, _WPS_URI, _shape_xml(400, 60, text_box=True))
        self.assertEqual(count, 0)
        self._assert_kept(element, 400, 60)

    def test_shape_group_is_kept(self):
        # AC-1, AC-4
        element, count = self._run(612, 792, _WPG_URI, _group_xml(612, 792))
        self.assertEqual(count, 0)
        self._assert_kept(element, 612, 792)

    def test_inline_picture_is_still_capped(self):
        # AC-2
        document = docx.Document()
        inline = document.part.new_pic_inline(io.BytesIO(png_bytes(2000, 1000)))
        _drawing_in_new_paragraph(document, inline)
        self.assertEqual(resize_pictures(document, 216, 288, "StaticImage"), 1)
        extent = inline.find(qn("wp:extent"))
        self.assertAlmostEqual(int(extent.get("cx")), _emu(216), delta=1)
        self.assertAlmostEqual(int(extent.get("cy")), _emu(108), delta=1)

    def test_picture_inside_a_text_box_is_capped_but_the_text_box_is_not(self):
        # AC-2
        document = docx.Document()
        box = parse_xml(_anchor(2002, "Box", 400, 60, _WPS_URI, _shape_xml(400, 60, text_box=True)))
        _drawing_in_new_paragraph(document, box)
        inner = document.part.new_pic_inline(io.BytesIO(png_bytes(2000, 1000)))
        inner.find(qn("wp:docPr")).set("id", "2003")
        content = box.find(".//" + qn("w:txbxContent"))
        run = content.find(qn("w:p")).makeelement(qn("w:r"), {})
        drawing = run.makeelement(qn("w:drawing"), {})
        drawing.append(inner)
        run.append(drawing)
        content.find(qn("w:p")).append(run)

        self.assertEqual(resize_pictures(document, 216, 288, "StaticImage"), 1)

        inner_extent = inner.find(qn("wp:extent"))
        self.assertAlmostEqual(int(inner_extent.get("cx")), _emu(216), delta=1)
        self.assertAlmostEqual(int(inner_extent.get("cy")), _emu(108), delta=1)
        outer = box.find(qn("wp:extent"))
        self.assertEqual((int(outer.get("cx")), int(outer.get("cy"))), (_emu(400), _emu(60)))
        outer_xfrm = box.find(qn("wp:extent")).getparent().xpath("./a:graphic/a:graphicData/wps:wsp/wps:spPr/a:xfrm/a:ext")[0]
        self.assertEqual((int(outer_xfrm.get("cx")), int(outer_xfrm.get("cy"))), (_emu(400), _emu(60)))


if __name__ == "__main__":
    unittest.main()
