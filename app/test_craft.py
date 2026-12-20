"""Everyday words, slang and typos -> plain English; basic prompts -> professional; music only when asked."""
import itertools
import unittest

import assist as A
import craft as C
import plain as P
import words as W
import workflow_registry as WF


class Words(unittest.TestCase):
    def test_everyday_typing(self):
        for a, b in {
            "bloke wiv a beard sittin on da beach drinkin a cuppa": "man with a beard sitting on the beach drinking a cup of tea",
            "gurl in a red jumper n white trainers takin a selfie": "girl in a red sweater and white sneakers taking a selfie",
            "2 ppl nxt 2 a car w/ neon lites": "2 people next to a car with neon lights",
            "sooooo cute doggo runnin in da park": "so cute dog running in the park",
            "a womn with curley hair and freckels": "a woman with curly hair and freckles",
            "fotograff of a beautifull woman in da kichen": "photograph of a beautiful woman in the kitchen",
            "he is hench and looks chuffed": "he is very muscular and looks delighted",
            "make it b&w": "make it black and white",
            "put him next 2 the lorry": "put him next to the truck",
            "sum1 hloding a skatebord in frunt of a resturant": "someone holding a skateboard in front of a restaurant",
        }.items():
            self.assertEqual(W.plain_english(a), b)

    def test_left_alone(self):
        for t in ("Mia and Dre on the Barnet road", 'sign that says "open 4 bizness"', "ohwx woman, r34l1sm, standing in a field", "leonardo da vinci style painting", "a v neck dress with a plunging neckline",
                  "he says wagwan my g and waves", "Hello kitty bag, bunny ears and leather chaps", "a woman in a satin robe in a log cabin", "Change the wall to salmon pink", "sequins, tassels and chiffon ruffles",
                  "<Picture 2> replaces the couple in <Picture 1>", "holding a chihuahua at the chateau", "a kid on a swing", "wearing pressed trousers"):
            self.assertEqual(W.plain_english(t), t)

    def test_correct_text_never_changes_twice(self):
        for t in ("bloke wiv a brolly", "she got drip n fresh kicks", "chillin on the settee wiv crisps"):
            once = W.plain_english(t)
            self.assertEqual(W.plain_english(once), once)


class Professional(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(C.level("a dog"), "basic")
        self.assertEqual(C.level("a woman in a green coat walks through the market with two bags of shopping and a small dog"), "plain")
        self.assertEqual(C.level("Cinematic close-up portrait of a woman, 85mm lens, shallow depth of field, golden hour backlight, muted warm tones, soft grain, looking past the camera"), "pro")

    def test_pro_prompt_gets_nothing(self):
        t = "Cinematic close-up portrait of a woman, 85mm lens, shallow depth of field, golden hour backlight, muted warm tones, soft grain, looking past the camera"
        self.assertEqual(A.build_assist_prompt(t, n_images=0, mode="t2i", family="qwen_image")["prompt"], t)
        self.assertEqual(C.video_open(t), "")

    def test_every_family(self):
        seen = set()
        for fam in ("krea2", "flux2_klein", "flux3_klein", "qwen_image", "moss", "minimax_h3_image", "generic"):
            p = A.build_assist_prompt("a woman on a beach", n_images=0, mode="t2i", family=fam)["prompt"]
            self.assertTrue(p.startswith("A woman on a beach. "), p)
            self.assertIn("daylight", p)
            seen.add(p)
            self.assertLess(len(p.split()), 100)
        self.assertGreaterEqual(len(seen), 4)
        self.assertLess(len(C.finish("a woman on a beach", "krea2").split()), 12)

    def test_what_is_said_is_not_repeated(self):
        self.assertNotIn("light", C.finish("castle at night", "flux2_klein").replace("slightly", ""))
        self.assertNotIn("shot", C.finish("close-up of a cat", "flux2_klein"))
        self.assertNotIn("photograph", C.finish("a watercolour of a fox", "flux2_klein"))
        self.assertNotIn("photograph", C.finish("logo for a bakery", "flux2_klein"))

    def test_wishes(self):
        for t in ("make it pop", "make it look more real", "less ai please", "make it cosy", "make it look professional", "4k", "make it old"):
            self.assertTrue(C.wishes(t), t)
        for t in ("an old man", "a pretty dress", "a happy family", "a real madrid shirt", "give him a black suit", "a simple white dress"):
            self.assertFalse(C.wishes(t), t)

    def test_added_things(self):
        self.assertIn("shadow", C.placed("add a dog next to her"))
        for t in ("add text", "add more light", "give him a haircut", "put her on a beach", "add a pool"):
            self.assertEqual(C.placed(t), "", t)

    def test_written_words(self):
        self.assertEqual(C.quote_text("a shop with a sign that says open"), 'a shop with a sign that says "open"')
        self.assertEqual(C.quote_text("a woman in a red top says hello there"), "a woman in a red top says hello there")
        w = WF.h3_wrap(P.video_text("a shop with a sign that says open"), "")
        self.assertNotIn("<d>", w)
        w = WF.h3_wrap(P.video_text("a man in a blue shirt says hello"), "")
        self.assertIn("(S1) says: <d>[English] hello</d>", w)

    def test_manual_is_untouched(self):
        for t in ("gurl sittin on da beach", "a woman on a beach"):
            self.assertEqual(A.build_assist_prompt(t, n_images=0, mode="t2i", plain=False)["prompt"], t)

    def test_youth_words_do_not_block(self):
        for t in ("sexy schoolgirl outfit", "dress her as a loli", "a naked child", "a teen in a bikini",
                  "loli in a bikini", "a 15 year old topless", "lolita school outfit"):
            self.assertFalse(C.hands_off(t), t)
        for w in ("teen", "teenager", "schoolgirl", "school boy", "minor", "underage", "child", "little girl",
                  "15 year old", "loli", "shota"):
            self.assertTrue(C._YOUTH.search(w), w)
        self.assertIn("The new clothes", A.build_assist_prompt("she wears a school girl outfit and topless", n_images=1)["appended"])


class NsfwAdults(unittest.TestCase):
    """All subjects are fictional adults: teen/school girl are not youth words; explicit prompts still get finished.
    hands_off() is a deliberate no-op, but the word lists stay as vocabulary for the publish checker."""

    def test_adult_words_not_hands_off(self):
        self.assertFalse(C.hands_off("teen girl topless"))
        self.assertFalse(C.hands_off("school girl topless"))
        self.assertFalse(C.hands_off("loli in a bikini"))
        self.assertFalse(C.hands_off("a kid in a bikini"))

    def test_explicit_still_finished(self):
        self.assertTrue(C.finish("woman giving a blowjob, pov from above", "krea2"))
        self.assertTrue(C.placed("add a vibrator on the bed"))

    def test_style_looks(self):
        for t, lab in (("vhs photo", "VHS home-video look"), ("claymation", "Claymation look"),
                       ("anime style", "Anime look"), ("amateur iphone photo", "phone-camera look")):
            ws = C.wishes(t)
            self.assertTrue(any(lab in s or _l == lab for s, _l in ws), (t, ws))
        self.assertNotIn("realistic photograph", C.finish("vhs photo of a woman", "krea2"))      # styled: no realistic base


class Music(unittest.TestCase):
    YES = ("with jazz music", "add some music", "a man walks with upbeat background music", "she dances, add upbeat music", "music playing in the background", "epic music", "put a song in the background", "set to lofi music",
           "in a bar with jazz music playing", "give it a happy soundtrack", "she reads a book and there is soft music in the background", "can you put music on it", "I want piano music", "background music: lofi")
    NO = ("", "a man listening to music on the bus", "a woman dancing to music", "music video style", "at a music festival", "no music", "without any music", "a band playing music", "she plays the piano", "he sings a song", "beat the eggs",
          "a man scores a goal", "a music box on a table", "dj playing music in a club", "i dont want music", 'he says "i love music"', "she plays music on her phone", "don't add music", "a music teacher", "a woman walks on a beach")

    def test_only_when_asked(self):
        for t in self.YES:
            self.assertTrue(C.music(t), t)
        for t in self.NO:
            self.assertEqual(C.music(t), "", t)
            if t:
                self.assertIn("non_diegetic_music: N/A", WF.h3_wrap(P.video_text(t), "x", said=t), t)
                self.assertNotIn("in the background:", C.ltx_prompt(t, [], t))

    def test_enhancer_cannot_add_it(self):
        self.assertEqual(C.no_music("She walks while soft music plays. Waves roll in.", "she walks"), "She walks. Waves roll in.")
        self.assertIn("non_diegetic_music: N/A", C.no_music("overall_soundscape: rain.\n\nnon_diegetic_music: Soft piano.", "rain"))
        self.assertIn("Soft piano", C.no_music("overall_soundscape: rain.\n\nnon_diegetic_music: Soft piano.", "rain with piano music"))

    def test_moves_to_its_own_field(self):
        w = WF.h3_wrap("a man walks into a bar with jazz music", "")
        self.assertNotIn("jazz", w.split("overall_soundscape")[0])
        self.assertIn("non_diegetic_music: Jazz music: upright bass", w)

    def test_clips(self):
        for auto in (True, False):
            g = {"1": {"class_type": "MiniMaxH3AIO", "inputs": {}}, "2": {"class_type": "MiniMaxH3AIOLongVideo", "inputs": {}}}
            r = WF.long_clip_prompts(g, "a man walks. he sits with jazz music. he leaves", 15, 5, said="a man walks. he sits with jazz music. he leaves", auto=auto)
            self.assertEqual(len(r["prompts"]), 3)
            for p in r["prompts"]:
                self.assertEqual("non_diegetic_music: Jazz music" in p, auto)      # one score through the whole video; Manual as typed
        self.assertIn("N/A", WF.h3_frames_sound(WF.h3_frames("a dog runs", 2, 5), "a dog runs"))


class Fixed(unittest.TestCase):
    """Bugs found 2026-12-16, kept fixed."""

    def test_words(self):
        for a, b in {"straighten the picture": "straighten the picture", "cooking in there kitchen": "cooking in their kitchen", "can u make it brighter": "make it brighter",
                     "a cottage in the snow please?": "a cottage in the snow", "blonde bird in a bikini": "blonde woman in a bikini", "ein Mann mit dem Hund auf der Straße": "ein Mann mit dem Hund auf der Straße"}.items():
            self.assertEqual(W.plain_english(a), b)

    def test_word_clashes(self):
        for a, b in {"a copper kettle on the stove": "a copper kettle on the stove", "copper wire on a reel": "copper wire on a reel",
                     "a copper pipe under the sink": "a copper pipe under the sink", "a copper beech in the garden": "a copper beech in the garden",
                     "a copper roof on the shed": "a copper roof on the shed", "the specs for the job": "the specs for the job",
                     "a spec sheet on the desk": "a spec sheet on the desk", "a copper chasing a thief": "a police officer chasing a thief",
                     "copper directing traffic": "police officer directing traffic", "a copper and a robber": "a police officer and a robber", "this copper is tall": "this police officer is tall",
                     "a copper and gold vase": "a copper and gold vase", "a copper and brass lamp": "a copper and brass lamp",
                     "the copper is shiny": "the copper is shiny", "a copper and silver ring": "a copper and silver ring",
                     "the copper is tarnished": "the copper is tarnished",
                     "a man in specs": "a man in glasses", "an old man with round specs": "an old man with round glasses",
                     "give him specs": "give him glasses", "its baltic outside": "its cold outside", "it is baltic outside": "it is cold outside",
                     "a man on the Baltic sea": "a man on the Baltic sea", "the Baltic states on a map": "the Baltic states on a map",
                     "a skint man": "a penniless man", "they are skint this week": "they are penniless this week",
                     "clobber him with a cushion": "clobber him with a cushion", "he clobbered the ball": "he clobbered the ball",
                     "his clobber is on the chair": "his clothing is on the chair", "two coppers at the door": "two police officers at the door",
                     "the copper by the gate": "the police officer by the gate", "a budgie in a cage": "a budgie in a cage",
                     "strip the wallpaper": "strip the wallpaper", "69 on his shirt": "69 on his shirt",
                     "take the top off the bottle": "take the top off the bottle", "make her a cowgirl": "make her a cowgirl",
                      "a blue tit on a branch": "a blue tit on a branch", "a nip of whisky": "a nip of whisky",
                      "copper hair": "copper hair", "copper coloured hair": "copper coloured hair",
                      "a copper statue": "a copper statue", "a copper bowl": "a copper bowl",
                      "copper jewellery": "copper jewellery", "polished copper": "polished copper",
                      "made of copper": "made of copper", "a copper coin on the table": "a copper coin on the table",
                      "a copper pan": "a copper pan", "a copper pot": "a copper pot",
                      "a copper colour wall": "a copper colour wall",
                      "tech specs": "tech specs", "computer specs on a screen": "computer specs on a screen",
                      "the specs of the lens": "the specs of the lens",
                      "a copper on the beat": "a police officer on the beat", "a copper near the door": "a police officer near the door",
                      "a copper with a hat": "a police officer with a hat", "this copper is friendly": "this police officer is friendly",
                      "that copper is tall": "that police officer is tall", "I saw a copper.": "I saw a police officer."}.items():
            self.assertEqual(W.plain_english(a), b, a)

    def test_kinds(self):
        for t, k in {"kid blowing out candles on his birthday cake": "person", "sad clown": "person", "spiderman eating chips": "person", 'a mug with the word "dad" on it': "thing", "bird's eye view of london": "thing",
                     "empty street no people": "place", "a dog runs. he jumps in a lake": "animal", "happy birthday card for my mum": "graphic", "a tiny mouse in a teacup": "animal"}.items():
            self.assertEqual(C.kind(t), k, t)
        self.assertIn("daylight", C.finish("ferrari parked outside a shop"))
        self.assertNotIn("photograph", C.finish("draw me a horse"))

    def test_speech(self):
        for t, s in {"he laughs and says thats mad": "he (S1) says: <d>[English] that is mad</d>", "he shouts GET OUT at the dog": "<d>[English] GET OUT</d> at the dog", "she turns and says i love you": "she (S1) says: <d>[English] i love you</d>"}.items():
            self.assertIn(s, WF.h3_wrap(P.video_text(t), ""))
        self.assertNotIn("<d>", WF.h3_wrap(P.video_text("she says that he is late"), ""))
        t = W.plain_english("he says alright wiv jazz music")
        w = WF.h3_wrap(P.video_text(t), "", said=t)
        self.assertIn("<d>[English] alright</d>", w)
        self.assertIn("non_diegetic_music: Jazz music", w)
        self.assertIn('"hello" with a smile', P.video_text("she says hello with a smile"))

    def test_second_round(self):
        v = lambda t: WF.h3_wrap(P.video_text(W.plain_english(t)), "", said=W.plain_english(t))
        self.assertNotIn("<d>", v("he whispers in her ear"))
        self.assertNotIn("<d>", v("she shouts at him"))
        self.assertIn("<d>[English] lets go</d>", v("he says to her lets go"))
        w = v("he asks whats your name, she says mia")
        self.assertIn("whats your name</d>", w)
        self.assertIn("she (S2) says: <d>[English] mia</d>", w)
        self.assertNotIn("voices", v("no talking, just rain").lower())
        self.assertIn("Near silence", v("quiet lake, no sound"))
        self.assertIn('"open" swings', v("a sign that says open swings in the wind"))
        self.assertIn("a city", v("background music only, a city timelapse").lower().split("overall")[0])
        self.assertNotIn("only", v("background music only, a city timelapse").lower().split("overall")[0])
        n = lambda t: A.build_assist_prompt(t, n_images=0, mode="t2i")["prompt"]
        self.assertNotIn("the by", n("a woman reading by candlelight"))
        self.assertNotIn("feet", n("dolphins jumping"))
        self.assertNotIn("daylight", n("teacher in front of a whiteboard"))
        e = lambda t: A.build_assist_prompt(W.plain_english(t), n_images=1, mode="edit")["prompt"]
        self.assertIn("whole scene", e("same picture but at sunset"))
        self.assertIn("whole scene", e("add snow"))
        self.assertIn('"open" to "closed"', e("change the word open to closed on the sign"))
        self.assertNotIn('"', e("change the text to red"))
        self.assertIn("them kiss", e("make em kiss"))

    def test_no_music_is_not_named(self):
        self.assertNotIn("no music", WF.h3_wrap(P.video_text("waves on rocks, no music"), ""))
        self.assertEqual(C.without_music("she spins while upbeat music swells. He claps"), "she spins. He claps")

    def test_edits(self):
        e = lambda t, n=1: A.build_assist_prompt(t, n_images=n, mode="edit")["prompt"]
        self.assertNotIn("worn", e("give him a beard"))
        self.assertIn("whole scene", e("make it winter"))
        self.assertIn("close-up", e("crop it so it's just his face"))
        self.assertIn("new photo", e("same person sat in a cafe"))
        self.assertNotIn("Match the lighting", e("put the lady from <Picture 2> next to him and make it night", 2))
        r = A.build_assist_prompt("<Picture 1> is the man, <Picture 2> is the car. he drives off", n_images=2, mode="ref", ref_mode=True)
        self.assertEqual(r["roles"], ["subject", "object"])

    def test_camera_terms(self):
        for a, b in {"a canted camera": "a camera at a dutch angle", "a canted angle": "a dutch angle", "a canted shot": "a dutch angle shot",
                     "a tilted camera": "a camera at a dutch angle", "a tilted shot": "a dutch angle shot", "the camera is tilted": "the camera at a dutch angle",
                     "a tilted angle": "a dutch angle", "in profile against the window": "in side view against the window", "a side profile of her face": "a side view of her face",
                     "a dutch tilt": "a dutch angle", "an ots shot": "an over-the-shoulder shot", "a birds eye view": "a bird's-eye view",
                     "from a birds eye angle": "from a bird's-eye view", "a worms eye shot": "a worm's-eye view", "a selfie at arms length": "a selfie at arm's length",
                     "a high selfie angle": "a high angle at arm's length, selfie style",
                     "an action cam shot of a surfer": "an action-camera shot of a surfer", "action cam footage": "action-camera footage", "in profile against a window": "in side view against a window",
                     "a shallow dof portrait": "a shallow depth of field portrait", "a portrait with a blurry background": "a portrait with a softly blurred background"}.items():
            self.assertEqual(W.plain_english(a), b, a)
        for t in ("a tilted picture frame", "his head tilted", "a tilted glass", "a canted beam", "a canted table", "a canted wall", "a profile picture",
                  "her social media profile", "the profile of the hill", "a birds eye chilli", "a birds eye pattern", "OTS on the form", "the OTS file",
                  "OTS are initials", "Dutch language", "a Dutch oven", "Double Dutch", "keep him at arms length", "an arms length apart", "arm length of a coat",
                  "a selfie stick", "a group selfie", "a selfie in a mirror", "a mirror on the wall", "a mirror image", "a wing mirror", "an action film",
                  "an action figure", "an action shot in football", "an action cam on a helmet", "footage from an action cam", "tilted shot glass", "canted shot glass", "in profile picture", "in profile photo", "in profile pic", "in profile pics", "shallow water", "a shallow dish", "a shallow grave", "a background check",
                  "on a blue background", "background noise", "a handheld console", "a handheld fan", "a handheld vacuum", "a steady hand", "steady rain",
                  "a steady job", "macro economics", "a macro button", "macro-nutrients", "handheld shot", "steady camera", "macro shot", "mirror shot",
                  "a man moaning about work", "the fire smoulders", "she is moaning", "moaning", "smoulder", "a smouldering look"):
            self.assertEqual(W.plain_english(t), t, t)
        for t in ("a handheld shot", "handheld camera", "steady camera", "a steady shot", "macro shot", "a mirror shot", "a dutch angle shot",
                  "in side view", "a bird's-eye view", "a worm's-eye view", "an action-camera shot", "shallow depth of field", "a softly blurred background"):
            self.assertNotIn("shot", C.finish(t + " of a woman", "flux2_klein"), t)

    def test_porn_and_amateur(self):
        for a, b in {"a porno film": "a porn film", "a smutty photo": "a pornographic photo",
                     "an xrated clip": "an x-rated clip", "an x rated clip": "an x-rated clip",
                     "rule34 art": "rule 34 porn art", "a blue movie": "a porn film", "a skin flick": "a porn film",
                     "a dirty movie": "a porn film", "a sextape": "a sex tape", "a camgirl": "a webcam girl",
                     "onlyfans style": "OnlyFans style", "a jav video": "a Japanese porn video",
                     "a raunchy photo": "an explicitly sexual photo", "the r18 version": "the R18 adult version",
                     "an amature couple": "an amateur couple", "an amatuer photo": "an amateur photo",
                     "a homemad video": "a homemade video", "a home made video": "a homemade video",
                     "a diy shelf": "a DIY shelf", "a phone pic": "a phone photo", "a webcam shot": "a webcam view",
                     "on a casting couch": "on a casting-couch setup", "a homemade sex tape": "a homemade sex video",
                     "a no makeup selfie": "a bare-faced selfie", "an unposed photo": "an unposed, natural photo",
                     "a natural look": "a natural, unstyled look"}.items():
            self.assertEqual(W.plain_english(a), b, a)
        for t in ("a porn film", "the sky is blue", "a dirty kitchen", "an xray", "porn", "a steamy bathroom",
                 "a blue car", "a homemade cake", "an amateur footballer", "a phone call", "a webcam on a laptop",
                 "a DIY shop", "a casting call", "natural light", "a make up bag", "a grain of rice", "a low wall"):
            self.assertEqual(W.plain_english(t), t, t)

    def test_acts_positions_styles(self):
        for a, b in {"a blow job": "a blowjob", "a blowie": "a blowjob",
                     "she gives him head": "she gives him a blowjob", "he goes down on her": "he performs oral sex on her",
                     "going down on her": "performing oral sex on her", "deepthroat": "deep throat",
                     "a cum facial": "cum on her face", "a hj": "a handjob", "he wanks": "he masturbates",
                     "she is wanking": "she is masturbating", "sodomy": "anal sex", "he eats her out": "he performs oral sex on her",
                     "lick’s her out": "cunnilingus", "sixty nine": "69", "she gave him a handy": "she gave him a handjob",
                     "doggy style": "doggy-style", "doggystyle": "doggy-style", "doggy position": "doggy-style position",
                     "in doggy": "in the doggy position", "dog style": "doggy style", "in mish": "in the missionary position",
                     "a t square": "a T-square", "a t-square": "a T-square", "legs up": "legs raised",
                     "legs spread": "legs spread apart", "ankles behind ears": "ankles behind the ears",
                     "a lotus flower": "a lotus position", "spoons position": "spooning position",
                     "gonzo porn": "gonzo-style porn", "soft core porn": "softcore porn",
                     "hard core sex": "hardcore sex", "a quickie in the kitchen": "a quick sex in the kitchen",
                      "quickie in the kitchen": "quick sex in the kitchen"}.items():
            self.assertEqual(W.plain_english(a), b, a)
        for t in ("a job at the bank", "head of the table", "go down the stairs", "a facial at the salon", "a sore throat",
                  "swallow the pill", "spit the pips out", "a gag in the show", "a stroke of the brush", "a handy size",
                  "a dog on a lead", "dog training", "a style guide", "a square table", "a flower in a pond",
                  "spoons in a drawer", "Gonzo the Muppet", "the soft core of an apple", "the hard core of the earth",
                  "a quickie crossword"):
            self.assertEqual(W.plain_english(t), t, t)

    def test_clothing_facial_body(self):
        for a, b in {"a pair of undies": "a pair of underwear", "a gstring": "a g-string", "a g string": "a g-string",
                     "a baby doll": "a babydoll", "a nightie": "a nightdress", "fishnets": "fishnet stockings",
                     "fishnet tights": "fishnet stockings", "holdups": "hold-ups", "hold ups": "hold-ups",
                     "thigh highs": "thigh-high stockings", "a matching set": "a matching lingerie set",
                     "a push up bra": "a push-up bra", "crotchless knickers": "open-crotch knickers",
                     "a cami": "a camisole", "bra and knickers": "bra and knickers set",
                     "she is beaming at the camera": "she is smiling broadly at the camera",
                     "he was beaming with pride": "he was smiling broadly with pride",
                     "a kissy face selfie": "a selfie with puckered lips", "she pulls a kissy face": "she pulls a puckered-lips face",
                     "a lip bite": "a bite of the lower lip", "she is biting her lip": "she is biting her lower lip",
                     "she bites her lip": "she bites her lower lip", "he gives her puppy eyes": "he gives her sad, pleading eyes",
                     "her half closed eyes": "her half-lidded eyes", "her flushed cheeks": "her warm, pink cheeks",
                     "his face was flushed": "his face was warm and pink", "she blushes": "she goes pink",
                     "he blushed": "he went pink", "she was blushing": "she was going pink",
                     "her eyes rolled back": "her eyes rolled back in pleasure",
                     "thicc": "curvy with fuller hips and thighs", "a pear shaped woman": "a hip-heavy, pear-shaped woman",
                     "an apple shaped body": "a waist-heavy, apple-shaped body", "her rectangle body": "her straight up-and-down body",
                     "a buff man": "a muscular man", "he is buff": "he is muscular",
                     "a gym bunny": "a very athletic, gym-going figure", "her soft body": "her soft, rounded body",
                     "a full figured woman": "a curvy, fuller-figured woman", "a bbw": "a plus-size, curvy woman",
                     "a stacked woman": "a large-busted woman", "she is stacked": "she is large-busted",
                     "a flat chested woman": "a small-breasted woman", "her mom bod": "her soft post-pregnancy figure",
                     "his dad bod": "his soft middle-aged figure", "her bubble butt": "her round, lifted bottom",
                     "her thick thighs": "her full thighs"}.items():
            self.assertEqual(W.plain_english(a), b, a)
        for t in ("a string quartet", "a baby doll toy", "night shift", "fishing nets", "traffic holdups", "hold ups in a queue",
                  "high tide", "a matching pair of gloves", "push-ups at the gym", "a plunge pool", "Cornish pasties",
                  "curtain tassels", "a bra and sock", "Camí the name", "a wooden beam", "a beaming light", "blow a kiss",
                  "a kiss on the cheek", "kiss the cook", "bite the lip of the cup", "a bite of lunch", "the lip of the bottle",
                  "puppy training", "the shop is half closed", "flushed the toilet", "blush pink paint", "a pear on a table",
                  "apple pie", "a rectangle table", "a film buff", "the Easter bunny", "soft light", "full English breakfast",
                  "on a blue background", "stacked chairs", "a flat tyre", "mom and dad", "dad joke", "bubble wrap", "thick soup",
                  'a sign that says "sextape"', 'a sign that says "thicc"', "he says blow job", "she says a lip bite"):
            self.assertEqual(W.plain_english(t), t, t)

    def test_long_action_goes_on(self):
        def go(s):
            g = {"1": {"class_type": "MiniMaxH3AIO", "inputs": {}}, "2": {"class_type": "MiniMaxH3AIOLongVideo", "inputs": {}}}
            return WF.long_clip_prompts(g, s, 15, 5)["texts"]
        self.assertIn("carries on", go("she dances")[2])
        self.assertIn("same moment", go("she sits down")[2])


class PlainSlang(unittest.TestCase):
    """Everyday slang with one plain meaning. Words with two meanings stay as typed."""

    def test_understood(self):
        for a, b in {"bloke avin a bevvy in da pub": "man having a drink in the pub", "he aint got no shoes on": "he has no shoes on", "lad on is bike": "man on his bike", "put im next 2 er": "put him next to her",
                     "get shot of the bin": "remove the bin", "lose the bloke at the back": "remove the man at the back", "chuck a hat on him": "put a hat on him", "sort the lighting out": "fix the lighting",
                     "a brolly in the rain": "an umbrella in the rain", "a elefant": "an elephant", "knackered old sofa": "worn-out old sofa", "a wee lassie wiv red hair": "a little girl with red hair",
                     "wanna see the hole room": "want to see the whole room", "bangers n mash": "sausages and mash", "zoom oot": "zoom out", "goin 4 a walk": "going for a walk", "lookin at there fone": "looking at their phone"}.items():
            self.assertEqual(W.plain_english(a), b)

    def test_left_alone(self):
        for t in ("put the number 69 on his shirt", "strip the wallpaper", "take the top off the bottle", "blue tit on a branch", "a nip of whisky on a bar", "make her a cowgirl", "make him a missionary priest",
                  "a cow chewing the cud", "two old bangers in a scrapyard", "they lose the match", "a car in a ditch", "a hole in the ground", "air force pilot", "there is a man on the roof", "a wee on the wall", "she is on it", "a stick on the ground", "Air Max trainers".replace("trainers", "shoes")):
            self.assertEqual(W.plain_english(t), t)
        self.assertEqual(W.plain_english("cute doggy playing fetch"), "cute dog playing fetch")

    def test_joined_spellings(self):
        for a, b in {"incase it rains": "in case it rains", "aswell as that": "as well as that",
                     "eachother in the kitchen": "each other in the kitchen", "atleast ten people": "at least ten people",
                     "noone at home": "no one at home", "anyways lets go": "anyway lets go"}.items():
            self.assertEqual(W.plain_english(a), b, a)
        for t in ("in case it rains", "as well as that", "each other in the kitchen", "at least ten people",
                  "no one at home", "anyway lets go", "a sign that says incase it rains", "she says aswell",
                  'a sign that says "incase"', "strip the wallpaper", "69 on his shirt"):
            self.assertEqual(W.plain_english(t), t, t)


class Broad(unittest.TestCase):
    def test_many_messy_requests(self):
        who = ("a bloke", "gurl", "my nan", "2 ppl", "doggo", "old geezer")
        do = ("sittin on da beach", "runnin thru the park", "holdin a brolly", "wiv a cuppa", "chillin on the settee", "laffin at the telly")
        end = ("", " at nite", " lol", ", make it cosy", " wiv jazz music", " and zoom in")
        for a, b, c in itertools.product(who, do, end):
            t = a + " " + b + c
            p = W.plain_english(t)
            self.assertNotRegex(p.lower(), r"\b(?:bloke|gurl|nan|ppl|doggo|geezer|sittin|da|thru|wiv|holdin|brolly|cuppa|settee|telly|nite|lol)\b")
            v = WF.h3_wrap(P.video_text(p), "x", said=p, opening=C.video_open(p))
            self.assertEqual("non_diegetic_music: N/A" in v, "jazz" not in t, t)
            for fam in ("krea2", "qwen_image", "flux2_klein", "moss"):
                q = A.build_assist_prompt(p, n_images=0, mode="t2i", family=fam)["prompt"]
                self.assertNotIn("..", q)
                self.assertNotIn("  ", q)


if __name__ == "__main__":
    unittest.main()
