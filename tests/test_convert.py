"""Unit tests on a synthetic AutoPlay 4 project (no real CD content needed).
Run: python3 -m unittest discover -s tests
"""
import json
import os
import tempfile
import unittest

from autoplay_to_html import am4
from autoplay_to_html.build import build, load_config, norm_ref
from autoplay_to_html.resolve import Resolver

ACTION = """<Action name="{name}"><Type>{t}</Type><Function>0</Function><DTIndentLevel>{ind}</DTIndentLevel><Enabled>1</Enabled>
<ErrorHandling><UserNotificationMode>2</UserNotificationMode><CustomErrorMessage/><OnErrorAction>0</OnErrorAction><JumpToLabel/></ErrorHandling>{params}</Action>"""


def action(name, t, ind=0, **params):
    return ACTION.format(name=name, t=t, ind=ind, params="".join("<%s>%s</%s>" % (k, v, k) for k, v in params.items()))


def obj(t, name, rect, events="", body=""):
    l, top, r, b = rect
    return ("<Object><Type>%d</Type><Name>%s</Name><VisibleAtDesignTime>1</VisibleAtDesignTime><VisibleAtRunTime>1</VisibleAtRunTime>"
            "<Locked>0</Locked><LockSize>0</LockSize><ToolTip/><Cursor>1</Cursor><Coordinates><Top>%d</Top><Bottom>%d</Bottom>"
            "<Left>%d</Left><Right>%d</Right></Coordinates><Hotkey><VirtualKey>0</VirtualKey><Modifiers>0</Modifiers></Hotkey>%s%s</Object>"
            ) % (t, name, top, b, l, r, events, body)


TEXT = ("<Text><Body>{body}</Body><NormalColor format=\"decimal\">94</NormalColor><HighlightColor format=\"decimal\">255</HighlightColor>"
        "<MouseDownColor format=\"decimal\">16777215</MouseDownColor><FontName>Arial</FontName><StyleName>Bold</StyleName>"
        "<CharacterSet>0</CharacterSet><Height>4294967264</Height><Weight>700</Weight><Italic>0</Italic><Underline>0</Underline>"
        "<StrikeOut>0</StrikeOut><Alignment>1</Alignment><AntiAlias>1</AntiAlias><VerticalCenter>0</VerticalCenter>"
        "<MouseOverSound>Audio\\High1.wav</MouseOverSound><MouseOverIsExternal>0</MouseOverIsExternal>"
        "<MouseClickSound/><MouseClickIsExternal>0</MouseClickIsExternal></Text>")


def page(name, bg, objects, events=""):
    return ("<Page><Name>%s</Name><WindowTitle>Demo</WindowTitle><Background><Type>2</Type><TopColor format=\"decimal\">0</TopColor>"
            "<BottomColor format=\"decimal\">0</BottomColor><ParentPage/><ShowParentDT>1</ShowParentDT><NormalImage><Filename>%s</Filename>"
            "</NormalImage><MouseOverImage><Filename/></MouseOverImage><MouseDownImage><Filename/></MouseDownImage></Background>"
            "<Event><Name>On Show</Name>%s</Event>%s</Page>") % (name, bg, events, "".join(objects))


def project_xml():
    quit_events = ("<Event><Name>On Mouse Click</Name>"
                   + action("Message Box", 5, DialogTitle="Demo", DialogMessage="Quit?", Icon=3, Variable="%Result%", DialogType=1, DefaultButton=0)
                   + action("IF", 200, Condition='%Result%="Yes"') + action("Exit", 2, ind=1) + action("END IF", 201)
                   + "</Event>")
    p1 = page("main", "Images\\back.bmp", [
        obj(1, "Text1", (10, 10, 110, 40), "<Event><Name>On Mouse Click</Name>%s</Event>" % action("Jump", 1, PageName="media"),
            TEXT.format(body="\u2022 media")),
        obj(1, "Text2", (10, 50, 110, 80), "<Event><Name>On Mouse Click</Name>%s</Event>" % action("Open", 7, FileName="%SrcDir%\\Foto\\", Verb="open", WorkingDir="", RunMode=0),
            TEXT.format(body="photos")),
        obj(1, "Text3", (10, 90, 110, 120), quit_events, TEXT.format(body="quit")),
    ])
    p2 = page("media", "Images\\back.bmp", [
        obj(7, "MediaPlayer1", (0, 0, 200, 150), "",
            "<MEDIA_PLAYER><MovieFile>%SrcDir%\\Audio\\song.mp3</MovieFile><AutoStart>1</AutoStart><ShowControls>1</ShowControls>"
            "<AllowClickToPlay>0</AllowClickToPlay><BackColor>0</BackColor></MEDIA_PLAYER>"),
        obj(5, "Flash1", (0, 0, 100, 100), "", "<FLASH><Filename>%SrcDir%\\gallery\\viewer.swf</Filename><ScaleMode>0</ScaleMode>"
            "<Quality>3</Quality><OverrideBGColor>0</OverrideBGColor><BGColor>0</BGColor><AutoStart>1</AutoStart><Loop>1</Loop></FLASH>"),
    ], events=action("Load", 105, MP3File="%SrcDir%\\Audio\\song.mp3", External=1))
    return ("<AutoPlayMediaStudioDocument><AMS40Version>4.0.0.0</AMS40Version><AMS40Type>Commercial</AMS40Type>"
            "<ProjectInfo><DistributionFolderPath>F:\\out\\</DistributionFolderPath><StartupPage>%PageFirst%</StartupPage>"
            "<WindowStyles><ShowTitleBar>0</ShowTitleBar><ShowWindowBorder>0</ShowWindowBorder><FullScreen>0</FullScreen>"
            "<Width>320</Width><Height>240</Height></WindowStyles></ProjectInfo>"
            "<BuildSettings><ExecutableFilename>autorun.exe</ExecutableFilename></BuildSettings>" + p1 + p2 +
            "</AutoPlayMediaStudioDocument>").encode("cp1250")


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class ParseTests(unittest.TestCase):
    def test_parse(self):
        p = am4.parse(project_xml())
        self.assertEqual(p["version"], "4.0.0.0")
        self.assertEqual((p["window"]["width"], p["window"]["height"]), (320, 240))
        self.assertEqual([pg["name"] for pg in p["pages"]], ["main", "media"])
        t = p["pages"][0]["objects"][0]
        self.assertEqual(t["kind"], "text")
        self.assertEqual(t["text"], "\u2022 media")          # cp1250 bullet decoded
        self.assertEqual(t["colors"], ["#5e0000", "#ff0000", "#ffffff"])
        self.assertEqual(t["font"]["px"], 32.0)              # lfHeight -32
        self.assertEqual(t["rect"], [10, 10, 110, 40])
        self.assertEqual(t["sounds"]["over"], "Audio\\High1.wav")
        quit_acts = p["pages"][0]["objects"][2]["events"]["On Mouse Click"]
        self.assertEqual([a["name"] for a in quit_acts], ["Message Box", "IF", "Exit", "END IF"])
        self.assertEqual(quit_acts[1]["params"]["Condition"], '%Result%="Yes"')
        self.assertEqual(p["pages"][1]["objects"][0]["kind"], "media")
        self.assertEqual(p["pages"][1]["events"]["On Show"][0]["params"]["MP3File"], "%SrcDir%\\Audio\\song.mp3")

    def test_helpers(self):
        self.assertEqual(am4.colorref(0x0000FF), "#ff0000")
        self.assertEqual(am4.colorref(0xFF0000), "#0000ff")
        self.assertEqual(am4.font_px(4294967275), 21.0)
        self.assertEqual(norm_ref("%SrcDir%\\Foto\\"), "%srcdir%/foto/")

    def test_rejects_other_xml(self):
        with self.assertRaises(ValueError):
            am4.parse(b"<Other/>")


class ResolveTests(unittest.TestCase):
    def test_resolution_rules(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "cd", "VIDEOS", "Clip.MPG"))
            write(os.path.join(d, "cd", "foto", "a.jpg"))
            write(os.path.join(d, "res", "Images", "back.webp"))
            write(os.path.join(d, "res", "_mapa", "map.png"))
            r = Resolver(os.path.join(d, "cd"), [os.path.join(d, "res")])
            self.assertTrue(r.resolve("%SrcDir%\\videos\\clip.mpg")["path"].endswith("Clip.MPG"))       # case-insensitive
            hit = r.resolve("Images\\back.bmp")
            self.assertTrue(hit["path"].endswith("back.webp") and hit["substituted"])                   # sibling extension
            self.assertEqual(r.resolve("%SrcDir%\\foto\\")["kind"], "dir")
            self.assertTrue(r.resolve("E:\\Work0\\Proj\\_mapa\\map.bmp")["path"].endswith("map.png"))   # old absolute path
            self.assertIsNone(r.resolve("%SrcDir%\\missing.doc"))
            self.assertIsNone(r.resolve("%SrcDir%\\back.bmp"))                                          # %SrcDir% stays on the CD


class BuildTests(unittest.TestCase):
    def test_build(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        with tempfile.TemporaryDirectory() as d:
            proj = os.path.join(d, "work", "demo.am4")
            write(proj, project_xml())
            bmp = os.path.join(d, "work", "Resources", "Images", "back.bmp")
            os.makedirs(os.path.dirname(bmp))
            Image.new("RGB", (320, 240), (10, 20, 30)).save(bmp)
            write(os.path.join(d, "work", "Resources", "Audio", "High1.wav"), b"RIFF")
            write(os.path.join(d, "cd", "Audio", "song.mp3"), b"ID3")
            for n in ("1.jpg", "2.jpg"):
                write(os.path.join(d, "cd", "Foto", n), b"\xff\xd8")
            write(os.path.join(d, "cd", "gallery", "images", "g1.jpg"), b"\xff\xd8")
            cfg_path = os.path.join(d, "demo.json")
            with open(cfg_path, "w") as f:
                json.dump({"title": "Demo", "project": "work/demo.am4", "cd_root": "cd", "output": "out"}, f)
            r = build(load_config(cfg_path), log=lambda *a: None)
            out = os.path.join(d, "out")
            self.assertEqual(r["missing"], [])
            for f in ("index.html", "player.js", "player.css", "project.js", "build-report.md", "images/back.png"):
                self.assertTrue(os.path.exists(os.path.join(out, f)), f)
            src = open(os.path.join(out, "project.js"), encoding="utf-8").read()
            proj = json.loads(src[src.index("=") + 1:].rstrip().rstrip(";"))
            self.assertEqual(proj["assets"]["images/back.bmp"]["url"], "images/back.png")
            self.assertEqual(proj["assets"]["%srcdir%/foto/"]["kind"], "folder")
            self.assertEqual(len(proj["assets"]["%srcdir%/foto/"]["items"]), 2)
            self.assertEqual(proj["assets"]["%srcdir%/gallery/viewer.swf"]["kind"], "slideshow")  # missing swf, photos survive
            self.assertIn("{{", open(os.path.join(os.path.dirname(__file__), "..", "autoplay_to_html", "runtime", "index.html")).read())
            self.assertNotIn("{{", open(os.path.join(out, "index.html")).read())


if __name__ == "__main__":
    unittest.main()
