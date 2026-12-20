"""plain.py: whatever is typed is understood, never argued with, never lost. No model, no ComfyUI, nothing generated."""
import itertools
import re
import sys
import unittest

sys.dont_write_bytecode = True
import assist as A
import plain as P


def edit(text, n=1, **kw):
    return A.build_assist_prompt(text, n_images=n, **kw)


class Understands(unittest.TestCase):
    def test_slips(self):
        r = edit("she is drinking a orange spritzer with a orange slice")
        self.assertIn("an orange spritzer with an orange slice", r["prompt"])
        self.assertEqual(P.tidy('logo that says "a orange sat"', 0), 'logo that says "a orange sat"')

        for a, b in (("a astronaut", "an astronaut"), ("a uniform", "a uniform"), ("plan a and b", "plan a and b"), ("a unicorn", "a unicorn"),
                     ("a European car", "a European car"), ("a umbrella", "an umbrella"), ("a used car", "a used car")):
            self.assertEqual(P.tidy(a, 1), b)

    def test_run_on_is_split(self):
        self.assertIn("remove the baby. She is holding a coffee", edit("remove the baby she is holding a coffee instead")["prompt"])
        self.assertNotIn(". ", P.tidy("remove the phone she is holding", 1))
        self.assertNotIn(". ", P.tidy("change the colour of the cup she is holding to red", 1))

    def test_full_body_is_a_new_framing(self):
        a = edit("full body she is wearing blue jeans")["appended"]
        self.assertIn("one seventh", a)
        self.assertNotIn("framing stay the same", a)
        self.assertNotRegex(a, r"Keep [^.]*\bclothes\b")

    def test_new_place_is_not_kept(self):
        a = edit("she is sitting on a bench in the park")["appended"]
        self.assertNotRegex(a, r"The background[^.]* stay")

    def test_simple_edit_keeps_the_old_line(self):
        self.assertEqual(edit("make her smile")["appended"], "Keep the rest of <Picture 1> unchanged except for the requested edit.")

    def test_drink_goes_to_the_mouth_and_one_arm_moves(self):
        a = edit("she is drinking a coffee")["appended"]
        self.assertIn("at her mouth", a)
        self.assertIn("exactly two arms", a)

    def test_only_the_hair_from_the_other_picture(self):
        r = edit("make her hair like picture 2", 2)
        self.assertEqual(r["intent"], "part_transfer")
        self.assertIn("face in <Picture 2> is not used", r["appended"])
        self.assertEqual(edit("give her the face and hair of picture 2", 2)["intent"], "head_swap")

    def test_krea_gets_one_short_line(self):
        for t in ("she is drinking a coffee", "turn her back facing", "full body in a red dress", "make her smile"):
            a = edit(t, style="krea_edit")["appended"]
            self.assertNotIn("Keep the", a)
            self.assertLess(len(a.split()), 60, t)

    def test_never_keeps_what_you_mention(self):
        for t in ("give him a haircut and a black suit and put him in a office", "she needs a red dress turn her around", "swap the hoodie for a leather jacket and sit him down"):
            self.assertNotRegex(edit(t)["appended"], r"Keep the [^.]*(?<!other )\bclothes\b", t)
        self.assertNotIn("only the lighting", edit("make it night time and make her smile")["appended"])
        self.assertIn("only the lighting", edit("make it night time")["appended"])
        self.assertNotIn("original pixel", edit("zoom out and make her smile")["appended"])
        self.assertNotIn("hair", edit("Remove the woman's hair she is bald")["appended"].split("Keep")[1])

    def test_off_sends_your_words(self):
        for n in (0, 1, 2):
            t = "she is drinking a orange spritzer remove the baby she is sat down"
            r = edit(t, n, enabled=False)
            self.assertEqual(r["prompt"], t)

    def test_manual_is_as_before(self):
        t = "she is sat on the floor drinking a orange juice"
        self.assertEqual(edit(t, 0, plain=False)["prompt"], t)
        r = edit(t, 1, plain=False)
        self.assertTrue(r["prompt"].startswith(t))
        self.assertEqual(r["appended"], "Keep the rest of <Picture 1> unchanged except for the requested edit.")
        self.assertEqual(r["read"], [])

    def test_new_pictures(self):
        r = edit("a woman taking a selfie", 0, mode="t2i")
        self.assertIn("no phone in sight", r["prompt"])
        self.assertNotIn("<Picture", r["prompt"])
        self.assertEqual(edit("a red apple on a table", 0, mode="t2i", plain=False)["prompt"], "a red apple on a table")


class Video(unittest.TestCase):
    def test_scenes_never_shift(self):
        for t in ("She walks in. She drinks a coffee. She waves at him and smiles. He says hello everyone.",
                  "Scene 1 (3s): she is texting. Scene 2 (4s): she eats an apple.",
                  "0-3s: he plays a guitar\n3-6s: he stands up"):
            v = P.video_text(t)
            self.assertEqual(len(re.findall(r"[.!?](?:\s|$)", v)), len(re.findall(r"[.!?](?:\s|$)", t)), v)
            self.assertEqual(v.count("\n"), t.count("\n"))
            self.assertEqual(re.findall(r"\d+", v), re.findall(r"\d+", t))

    def test_sound_and_music(self):
        self.assertIn("waves rolling in", P.sounds("a dog running on the beach"))
        self.assertNotIn("waves rolling in", P.sounds("she waves at the camera"))
        self.assertFalse(P.music("a man by the fire with no music"))
        self.assertEqual(P.music("with upbeat jazz music").split(":")[0], "Upbeat jazz music")
        self.assertEqual(P.music("she drinks a spritzer with jazz music").split(":")[0], "Jazz music")


WHO = ["she is", "the woman is", "he's", "the man in the blue shirt is", "they are", "her and him are", "a dog is", "picture 1 is", ""]
DO = ["drinking a orange juice", "holding up a umbrella", "sat down on the floor", "stood up", "back facing looking over her shoulder", "side profile left",
      "laying on the bed reading a book", "eating a apple", "texting on her phone", "jumping", "leaning against the wall", "crossing her arms", "full body",
      "making a peace sign", "walking a dog", "blahing the wibble", "wearing a red dress and black boots", "in a full body suit", "smiling"]
REST = ["", " in the park at night", " and then waves", " instead of the baby", " keep everything else the same", " remove his hat", " with picture 2", " hands on hips",
        " zoom out", ", no people in the background", " & a cup of tea!!!", " \U0001F600", " turn her around full body"]


class Anything(unittest.TestCase):
    """9 x 19 x 13 = 2,223 messy sentences, through every writer."""

    def test_nothing_breaks_or_contradicts(self):
        seen = 0
        for w, d, e in itertools.product(WHO, DO, REST):
            t = ("%s %s%s" % (w, d, e)).strip()
            two = 2 if "picture 2" in t else 1
            for r in (edit(t, two), edit(t, two, style="krea_edit"), edit(t, 0, mode="t2i"), edit(t, two, ref_mode=True)):
                seen += 1
                out = r["prompt"]
                for bad in ("{", "}", "None", "  ", "..", " ,", "exactly exactly"):
                    if bad not in t:
                        self.assertNotIn(bad, out.replace("\n", "|"), t)
                self.assertNotRegex(r["appended"], r"(?:^|[.] )[a-z]", t)
                self.assertNotRegex(out, r"\ba (?:orange|apple|umbrella)\b", t)
            a = edit(t, two)["appended"]
            if re.search(r"full body(?! suit)|zoom out", t):
                self.assertNotIn("framing stay the same", a, t)
            if "in the park" in t:
                self.assertNotRegex(a, r"The background[^.]* stay", t)
            if "red dress" in t and "Keep the" in a:
                self.assertNotRegex(a, r"Keep the face[^.]*(?<!other )\bclothes\b", t)
            v = P.video_text(t)
            self.assertNotRegex(v, r"[{}]|\bNone\b", t)
            # every word that carries meaning is still there
            lost = [x for x in re.findall(r"[a-z]{5,}", d.lower()) if x not in v.lower() and x not in ("laying", "stood", "facing")]
            self.assertFalse(lost, "%s -> %s" % (t, v))
        self.assertGreater(seen, 8000)

    def test_odd_input(self):
        for t in ("", " ", ".", "???", "\n\n", "a" * 5000, "<Picture 9>", "éè 你好", "{x}", "%s %d", "she", "no", "{p} is drinking a tea"):
            for n in (0, 1, 2):
                edit(t, n)
                edit(t, n, style="krea_edit")
            P.video_text(t)
            P.sounds(t)
            P.music(t)

    def test_fast(self):
        import time
        a = time.time()
        for _ in range(50):
            edit("she is stood up full body wearing blue jeans and holding a umbrella in the park at night next to the tree " * 3)
        self.assertLess((time.time() - a) / 50, 0.1)


class TopAndBottom(unittest.TestCase):
    """"put her in black shorts" took her bikini top off: the words added said "the new clothes replace the old ones"."""

    def sent(self, text):
        return A.build_assist_prompt(P.tidy(text, 1), n_images=1, mode="edit", family="minimax").get("appended") or ""

    def test_bottoms_leave_the_top(self):
        for t in ("put her in tight black cotton booty shorts that have white trim, inseams and outseams. Do not edit anything else.", "put him in blue jeans",
                  "put her in a red skirt", "put her in black bikini bottoms", "keep her top and put her in black shorts", "put her in shorts at the top of a hill"):
            a = self.sent(t)
            self.assertRegex(a, r"only what is worn on (?:her|his) lower half", t)
            self.assertRegex(a, r"on (?:her|his) upper half stays on, exactly as it is", t)
            self.assertIn("other clothes", a, t)

    def test_tops_leave_the_bottoms(self):
        for t in ("put her in a top", "put her in a white t-shirt", "put him in a dress shirt", "put her in a red bikini top", "put her in a white top, leave her shorts alone"):
            a = self.sent(t)
            self.assertRegex(a, r"only what is worn on (?:her|his) upper half", t)
            self.assertRegex(a, r"on (?:her|his) lower half stays on, exactly as it is", t)

    def test_over_the_top(self):
        self.assertIn("goes on over what", self.sent("put her in a red jacket"))
        self.assertIn("goes on over what", self.sent("put her in a suit jacket"))

    def test_whole_looks_are_as_before(self):
        for t in ("put her in a red dress", "dress him in a black suit", "put her in a red bikini", "put her in shorts and a t-shirt", "put her in a white top with a red skirt",
                  "put her in black shorts instead of her dress", "put her in a shirt dress", "put her in black shorts. put her in a white t-shirt"):
            a = self.sent(t)
            self.assertNotIn(" half", a, t)
            self.assertIn("The new clothes replace the old ones there", a, t)

    def test_a_piece_the_words_change_is_not_promised_to_stay(self):
        a = self.sent("put her in black shorts and make her top red")
        self.assertIn("upper half stays on.", a)
        self.assertNotIn("other clothes", a)

    def test_every_garment_is_in_one_group(self):
        for g in P._GARMENT.replace("t-?shirt", "t-shirt").replace("armou?r", "armour").split("|"):
            self.assertTrue(P._WORN.fullmatch(g), g)


class Nsfw(unittest.TestCase):
    """Fictional adults: the acts get geometry, and nothing everyday gets mistaken for one."""

    def test_acts_get_geometry(self):
        a = edit("he fucks her from behind on the bed")["appended"]
        for w in ("on all fours", "hands on her waist", "exactly two arms and two legs"):
            self.assertIn(w, a)
        self.assertIn("in her mouth", edit("she gives him head while he stands")["appended"])
        self.assertIn("on top of him", edit("woman riding him, seen from the side")["appended"])
        self.assertIn("seen from the side", edit("woman riding him, seen from the side")["appended"])

    def test_acts_are_one_line_for_krea(self):
        for t in ("he fucks her from behind", "she gives him a blowjob", "she is masturbating on the bed"):
            a = edit(t, style="krea_edit")["appended"]
            self.assertTrue(a, t)
            self.assertNotIn("Keep the", a)
            self.assertLess(len(a.split()), 60, t)

    def test_everyday_words_are_not_acts(self):
        for t in ("she rides a horse in the field", "the 69 bus on the high street", "a missionary priest in a church",
                  "fucking huge tits on a statue of a goddess", "she is sitting in a cafe drinking a coffee",
                  "cute doggy playing fetch", "two spoonfuls and spoons in a drawer"):
            for n in (1, 2):
                self.assertFalse(P.read(t, n, "edit")["acts"], t)

    def test_body_change_gets_a_sentence_and_keeps_silent(self):
        a = edit("make her tits much bigger")["appended"]
        self.assertIn("breasts", a)
        self.assertNotIn("body shape", a)

    def test_underwear_removal_keeps_silent_about_clothes(self):
        a = edit("remove her panties. She has a hairy pussy")["appended"]
        self.assertIn("panties are gone", a)
        self.assertNotRegex(a, r"clothes exactly")
        self.assertIn("body shape", a)

    def test_leftright_garment_is_not_a_place(self):
        a = edit("put her in a school girl outfit")["appended"]
        self.assertNotIn("The setting is", a)

    def test_hold_of_her_parts_is_her_hand(self):
        a = edit("the woman is holding the base of his penis")["appended"]
        self.assertNotIn("His fingers", a)

    def test_longsentence_still_says_the_act(self):
        t = "she is kneeling on the bed at his hips with her hands steadying him and she is giving him a slow deep blowjob while he holds her hair"
        self.assertIn("in her mouth", edit(t)["appended"])


class SurfacesAndActs(unittest.TestCase):
    """Surfaces, new poses and acts get their geometry; everyday edits stay untouched."""

    def sent(self, text, n=1, **kw):
        return A.build_assist_prompt(P.tidy(text, n), n_images=n, mode="edit", **kw)["appended"] or ""

    def test_all_fours_gets_geometry(self):
        a = self.sent("put her on all fours on the bed")
        for w in ("on all fours", "palms", "two arms and two legs", "on the bed", "seen from behind"):
            self.assertIn(w, a)

    def test_cheeks_and_floor(self):
        a = self.sent("she is kneeling on the floor spreading her ass cheeks")
        self.assertIn("spreads", a)
        self.assertIn("floor", a)

    def test_side_and_sofa(self):
        a = self.sent("she is lying on her side on the sofa")
        self.assertIn("lies on", a)
        self.assertIn("sofa", a)

    def test_genitals_when_nude(self):
        self.assertIn("genitals are cleanly formed", self.sent("she is nude on the bed"))
        self.assertNotIn("genitals are cleanly formed", self.sent("he is nude on the bed"))

    def test_multi_picture_keeps_act(self):
        r = A.build_assist_prompt(P.tidy("the woman from img2 is on all fours on the bed in img1", 2), n_images=2, mode="edit")
        self.assertIn("on all fours", r["appended"])
        self.assertIn("Picture 2", r["appended"])

    def test_everyday_unchanged(self):
        self.assertNotIn("on the", self.sent("make the wall blue"))
        self.assertNotIn("genitals", self.sent("make her smile"))


class BareWords(unittest.TestCase):
    """topless and bottomless each say only their own half; a bare male chest says nothing."""

    def sent(self, text, n=1, **kw):
        return A.build_assist_prompt(P.tidy(text, n), n_images=n, mode="edit", **kw)["appended"] or ""

    def test_topless_stays_topless(self):
        a = self.sent("she is topless on the sofa")
        self.assertIn("breasts, nipples and areolas are bare", a)
        self.assertNotIn("completely nude", a)
        self.assertIn("other clothes", a)

    def test_bottomless(self):
        a = self.sent("she is bottomless on the bed")
        self.assertIn("pussy is bare", a)
        self.assertIn("genitals are cleanly formed", a)
        self.assertIn("other clothes", a)

    def test_nude_full(self):
        a = self.sent("she is nude on the bed")
        self.assertIn("completely nude", a)
        self.assertIn("genitals are cleanly formed", a)
        self.assertNotIn("other clothes", a)

    def test_male_topless_is_nothing(self):
        a = self.sent("he is topless on the sofa")
        self.assertNotIn("bare", a)
        self.assertNotIn("nude", a)

    def test_male_nude(self):
        a = self.sent("he is nude on the bed")
        self.assertIn("penis is in view", a)
        self.assertNotIn("pussy", a)

    def test_both_halves_is_nude(self):
        a = self.sent("she is topless and bottomless on the bed")
        self.assertIn("completely nude", a)


if __name__ == "__main__":
    unittest.main()
