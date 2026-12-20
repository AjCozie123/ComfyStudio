"""How people really type -> plain English the models know. Automatic only; no language model, instant.

  plain_english(text)   slang, text-speak, sound-it-out spelling, dropped letters and typos, put right
  changes(before, after) what was changed, for the 'Understood' line

Never touched: anything in quotes, <tags>, words somebody says ("he says wagwan"), names (a capital mid-sentence), words
with digits in them (LoRA triggers), and any word that is a real word already. A guess is only made when ONE common
picture word is clearly closest; otherwise the word is left exactly as typed. There is nothing here for sexual words:
they are not looked up, explained or improved, and go through as typed.
"""
from __future__ import annotations

import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))

# ------------------------------------------------------------------ 1. phrases (need the words around them)
_ANYONE = r"(?:she|he|they|it|i|we|you|(?:the|a|this|that|my) \w+)"
PHRASES = [
    (r"\bb ?& ?w\b|\bbnw\b", "black and white"), (r"\bw/o\b", "without"), (r"\bw/(?=\s|\w)\s*", "with "), (r"(?<=\w)\s+&\s+(?=\w)", " and "), (r"\bb/c\b", "because"),
    (r"\bu r\b", "you are"), (r"\br u\b", "are you"), (r"\bnxt (?:2|to)\b|\bnext 2\b", "next to"), (r"\b(want|going|need|has|have|got|trying|walks?|talks?|close|back|up) 2\b(?= [a-z])", r"\1 to"),
    (r"\b(look\w*|wait\w*|ready|good|time) 4\b(?= [a-z])", r"\1 for"), (r"\b2gether\b", "together"), (r"\b2day\b", "today"), (r"\b2nite\b|\btonite\b", "tonight"), (r"\bb4\b", "before"),
    (r"\bgr8\b", "great"), (r"\bl8r?\b", "late"), (r"\bsum1\b|\bsome1\b", "someone"), (r"\bevery1\b", "everyone"), (r"\bno1\b", "no one"), (r"\bany1\b", "anyone"), (r"\bm8s?\b", "friend"),
    (r"\binfront\b(?: of)?", "in front of"), (r"\bin front off\b", "in front of"), (r"\bontop\b(?: of)?", "on top of"), (r"\bnextto\b", "next to"), (r"\balot\b", "a lot"), (r"\babit\b", "a bit"),
    (r"\bincase\b", "in case"), (r"\baswell\b", "as well"), (r"\beachother\b", "each other"), (r"\batleast\b", "at least"), (r"\bnoone\b", "no one"), (r"\banyways\b", "anyway"),
    (r"\binside off?\b", "inside"), (r"\bof of\b", "of"), (r"\boff of\b", "off"), (r"\b(could|should|would|must) of\b", r"\1 have"),
    # dropped h, and short spellings that only mean one thing next to these words
    (r"\b(put|give|gave|show|make|made|get|let|behind|beside|near|with|wiv|next to|next 2|on|to|for) im\b", r"\1 him"), (r"\b(on|with|wiv|in|at|and|holding|wearing|riding|walking|for) is (?=(?:own |new |old |little |big )?(?:bike|mates?|dog|car|phone|fone|hands?|head|face|hat|coat|kids?|wife|missus|mum|nan|dad|bed|garden|house|shed|garage|chair|shoulders?|back|lap)\b)", r"\1 his "),
    (r"\b(put|give|gave|show|make|made|behind|beside|near|next to|next 2|on|with|wiv) er\b(?=\s|$)", r"\1 her"), (r"\b(long|short|blonde?|red|brown|black|curly|straight|messy|wavy|ginger|grey) air\b(?! (?:force|max))", r"\1 hair"),
    (r"\b(?:ain'?t|aint) got no\b", "has no"), (r"\b(?:ain'?t|aint) got\b", "has no"), (r"\b(is|it'?s|way|far|bit) 2 (?=(?:dark|bright|big|small|close|far|much|many|high|low|red|blurry|long|short|light)\b)", r"\1 too "),
    (r"\b(me|my) (nan|nana|mum|mam|dad|grandad|brother|sister|mate|missus|dog|cat|car|house|garden)\b", r"my \2"), (r"\b(the|a) hole (?=(?:room|body|house|thing|picture|place|scene|street|family|garden)\b)", r"\1 whole "),
    (r"\bcud (?=(?:you|u|we|i|he|she|it|be)\b)", "could "), (r"\bbangers (?:and|n|&) mash\b", "sausages and mash"), (r"\bgis (?=an?\b)", "give me "), (r"\b(going|goin|out|off|ready|up) 4 (?=an?\b)", r"\1 for "),
    (r"\bwee (?=(?:(?:old|red|blue|white|black|brown|cute|fluffy) )?(?:lass(?:ie)?|lad(?:die)?|girl|boy|bairn|dog|cat|puppy|kitten|bird|house|cottage|boat|car|village|shop|table|man|woman|one)s?\b)", "little "),
    (r"\b(at|on|with|in|holding|using|checking) there (?=f?(?:ph)?ones?\b)", r"\1 their "),
    # everyday ways of asking for an edit
    (r"\b(?:get shot of|bin off|do away with|ditch) (?=(?:the|her|his|their|that|this|all)\b)", "remove "), (r"(?:^|(?<=[,.;] )|(?<=\band )|(?<=\bplease ))lose (?=(?:the|that|this|all)\b)", "remove "),
    (r"(?:^|(?<=[,.;] )|(?<=\band )|(?<=\bplease ))(?:chuck|whack|stick|pop|bung|slap|shove) (?=(?:an?|some|the) (?:[\w-]+ ){1,3}(?:on|in|next to|behind|beside)\b)", "put "),
    (r"\bsort (the|her|his|their) ([\w-]+(?: [\w-]+)?) out\b", r"fix \1 \2"), (r"\bzoom oot\b", "zoom out"), (r"^aye,? ", ""), (r"\b(?:dead|well) (?=(?:nice|good|pretty|lovely|cool)\b)", "very "),
    (r"\b(?:knackered|clapped[- ]out)(?= (?:old )?(?:sofa|car|van|bike|chair|shoes|boots|building|house|couch|truck))", "worn-out"), (r"\bbutt(?:y|ies)\b", "sandwich"), (r"\b(?:in|at|outside) (?:a|the|da) caff\b", "in a cafe"),
    (r"\bspark(?:y|ie) (?=fix|on|in|at|wear|work|wir)", "electrician "), (r"\bon the hob\b", "on the stove"), (r"\bon (?:his|her|their|the) (?:hols|holidays?)\b|\b(?<!bank )hols\b", "on holiday"),
    # British everyday words the models read wrongly or don't know
    (r"\btrack(?:ie|y) ?(?:bottoms|bs)\b", "jogging bottoms"), (r"\btrackies\b", "tracksuit"), (r"\b(?:a |some )?cuppa\b|\ba brew\b", "a cup of tea"), (r"\bsmok(ing|in'?|es|e) (?:a |an? )?(?:fag|ciggie|ciggy|cig|rollie)\b", lambda m: "smoking a cigarette" if m.group(1).lower().startswith("in") else "smok%s a cigarette" % m.group(1).lower()),
    (r"\bfag packet\b", "cigarette packet"), (r"\bpint of (?:beer|lager|ale)\b", "pint glass of beer"), (r"\b(holding|hold|holds|drinking|drink|having|have|with|gets?|getting) a pint\b", r"\1 a pint glass of beer"), (r"\bdressing gown\b", "bathrobe"),
    (r"\bzebra crossing\b", "striped pedestrian crossing"), (r"\bbumbag\b", "belt bag"), (r"\bfairy lights\b", "string lights"), (r"\bchrimbo\b|\bcrimbo\b|\bxmas\b", "Christmas"), (r"\bbank hol(?:iday)?\b", "holiday"),
    (r"\bflat cap\b", "flat cap"), (r"\bhigh vis\b|\bhi ?-?vis\b", "bright yellow reflective safety vest"), (r"\bwheelie bin\b", "large wheeled bin"), (r"\bchippy\b", "fish and chip shop"), (r"\boff licen[cs]e\b|\boffy\b|\bcorner ?shop\b", "corner shop"),
    (r"\bdown the (pub|shops?|park|gym|beach)\b", r"at the \1"), (r"\b(up|round|over) (?:the )?town\b", "in town"), (r"\bround (?:hers|his|mine)\b", "at home"),
    (r"\b(it is|it'?s|is|so|very|proper|dead|absolutely|freezing) baltic\b(?! (?:sea|states|region|shield|coast))", r"\1 cold"),
    (r"\bots (?:shot|view|angle|camera)\b", "over-the-shoulder shot"), (r"\bbirds eye (?:shot|view|angle|camera)\b", "bird's-eye view"), (r"\bworms eye (?:shot|view|angle|camera)\b", "worm's-eye view"),
    (r"\btilted angle\b", "dutch angle"), (r"\bcanted camera\b", "camera at a dutch angle"), (r"\bcanted angle\b", "dutch angle"), (r"\bcanted shot\b(?! glass)", "dutch angle shot"),
    (r"\btilted camera\b", "camera at a dutch angle"), (r"\btilted shot\b(?! glass)", "dutch angle shot"), (r"\b(camera|shot) (?:is|was) tilted\b", r"\1 at a dutch angle"),
    (r"\bin profile\b(?! (?:(?:picture|photo|image)\b|\x01))", "in side view"), (r"\bside profile(?: shot)?\b", "side view"), (r"\bdutch tilt\b", "dutch angle"), (r"\b((?:selfie|photo(?:graph)?|picture|portrait|camera|phone|held|holding) at )arms length\b", r"\1arm's length"),
    (r"\b(?:high )?selfie angle\b", "high angle at arm's length, selfie style"), (r"\baction cam(?:era)? (shot|footage|view|angle)\b", r"action-camera \1"),
    (r"\bshallow dof\b", "shallow depth of field"), (r"\bblurry background\b", "softly blurred background"),
    # porn wording
    (r"\bporno\b", "porn"), (r"\bsmut\b", "porn"), (r"\bsmutty\b", "pornographic"),
    (r"\bx ?rated\b", "x-rated"), (r"\bxxx rated\b", "x-rated"), (r"\br18\b", "R18 adult"),
    (r"\brule ?34\b", "rule 34 porn"), (r"\b(?:blue movie|skin flick|dirty movie)\b", "porn film"),
    (r"\bsextape\b", "sex tape"), (r"\bcamgirl\b", "webcam girl"), (r"\bonly ?fans\b", "OnlyFans"),
    (r"\bjav\b", "Japanese porn"), (r"\braunchy\b", "explicitly sexual"), (r"\ba (explicitly sexual)\b", r"an \1"),
    # amateur / real-life wording
    (r"\b(?:amature|amatuer)\b", "amateur"), (r"\bhomemad\b", "homemade"), (r"\bhome made\b", "homemade"),
    (r"\bdiy\b", "DIY"), (r"\bphone pic\b", "phone photo"), (r"\bwebcam shot\b", "webcam view"),
    (r"\bcasting couch\b", "casting-couch setup"), (r"\bhomemade sex tape\b", "homemade sex video"),
    (r"\bno makeup\b", "bare-faced"), (r"\bunposed\b", "unposed, natural"), (r"\bnatural look\b", "natural, unstyled look"),
    # acts
    (r"\bblow job\b", "blowjob"), (r"\b(?:blowie|blowy)\b", "blowjob"), (r"\b(gives?|gave|give|giving) (him|her) head\b", r"\1 \2 a blowjob"),
    (r"\b(go|goes|went|going) down on\b", lambda m: {"go": "perform oral sex on", "goes": "performs oral sex on", "went": "performed oral sex on", "going": "performing oral sex on"}[m.group(1).lower()]),
    (r"\bdeep ?throat\b|\bdeap ?throat\b", "deep throat"), (r"\b(?:an? )?cum facial\b", "cum on her face"), (r"(?-i:\bhj\b)", "handjob"),
    (r"\bwanks\b", "masturbates"), (r"\bwanked\b", "masturbated"), (r"\bwanking\b", "masturbating"),
    (r"\bsodomy\b", "anal sex"), (r"\b(eats?|ate|eating) (her|him) out\b", lambda m: {"eat": "perform", "eats": "performs", "ate": "performed", "eating": "performing"}[m.group(1).lower()] + " oral sex on " + m.group(2)),
    (r"\blick(?:s|\u2019s|'s)? (?:her|him) out\b", "cunnilingus"), (r"\bsixty nine\b", "69"), (r"\b(gave|give|gives|giving) (her|him) a handy\b", r"\1 \2 a handjob"),
    (r"(?-i:\bbj\b)", "blowjob"),
    (r"\bin cowgirl\b(?!\s+(?:boots?|hat|outfit|costume|jeans|clothes|look))|\bin cowgirl position\b", "in the cowgirl position"),
    (r"\bin (?:the )?reverse cowgirl(?: position)?\b", "in the reverse cowgirl position"),
    (r"(?<![iI]n )(?<![tT]he )\breverse cowgirl\b(?!\s*(?:position))", "in the reverse cowgirl position"),
    (r"\btit ?ty? ?(?:wank|job|fuck)\b|\btity fuck\b", "titfuck"),
    (r"\bfoot ?job\b", "footjob"),
    (r"\b(?:strokes?|stroking|wanks?|wanking) (?:him|his cock|his dick|his penis)\b", "strokes his penis"),
    (r"\b(?:jerks?|jerking) (?:him|his cock|his dick) off\b|\bjerks? off\b|\bjerking off\b", "masturbating"),
    (r"\b(?:plays?|playing) with (?:herself|himself)\b|\b(?:fingers?|fingering) (?:herself|himself)\b", "masturbating"),
    (r"(?-i:\bcum ?shot\b)", "cumshot"),
    (r"\bcream ?pie\b", "creampie"),
    # positions
    (r"\bin doggy[- ]?style\b|\bin doggystyle\b|\bdoggie[- ]style\b", "in the doggy position"),
    (r"\bdoggy style\b", "doggy-style"), (r"\bdoggystyle\b", "doggy-style"), (r"\bdoggy position\b", "doggy-style position"),
    (r"\bin doggy\b", "in the doggy position"), (r"\bdog style\b", "doggy style"), (r"\bin mish\b", "in the missionary position"),
    (r"\bmish position\b", "missionary position"), (r"\bt[ -]square\b", "T-square"), (r"\blegs up\b", "legs raised"),
    (r"\blegs spread\b", "legs spread apart"), (r"\bankles behind ears\b", "ankles behind the ears"),
    (r"\bon (?:all|both) (?:4s|fours)\b|\b(?:on|onto) (?:her|his|their) (?:hands|hands and knees)\b", "on all fours"),
    (r"\b(spred|shreed|spead)(?:s|ing|ed)?\b(?= (?:her|his|their) (?:ass|arse|butt|bum) che)", "spreading"),
    (r"\b(?:cheaks|cheecks)\b", "cheeks"),
    (r"\bmoon(?:s|ing)?\b(?!\s*light)", "mooning"),
    (r"\bcell ?(?:fone|phone)\b", "phone"),
    (r"\b(?:vhs tape|video home system)\b", "vhs"),
    (r"\blotus flower\b", "lotus position"), (r"\bspoons position\b", "spooning position"),
    # styles
    (r"(?-i:\bgonzo\b)", "gonzo-style"), (r"\bsoft core\b(?= (?:porn|video|clip|scene|film)\b)", "softcore"), (r"\bclay ?mation\b", "claymation"),
    (r"\bhard core\b(?= (?:porn|sex|video|clip|scene|film)\b)", "hardcore"),     (r"\b(an? )?quickie\b(?= (?:in|on|with|at)\b|[.,!?]|$)", r"\1quick sex"),
    # clothing
    (r"\bundies\b", "underwear"), (r"\bg ?-?string\b", "g-string"), (r"\bbaby ?doll\b(?! toy\b)", "babydoll"), (r"\bnightie\b", "nightdress"),
    (r"\bfishnet tights\b", "fishnet stockings"), (r"\bfishnets\b", "fishnet stockings"), (r"(?<!traffic )\bhold ? ups\b(?! in a queue)|(?<!traffic )\bholdups\b", "hold-ups"),
    (r"\bthigh ?highs?\b", "thigh-high stockings"), (r"\bmatching set\b", "matching lingerie set"), (r"\bpush ?up bra\b", "push-up bra"),
    (r"\bcrotchless\b", "open-crotch"), (r"\bcami\b", "camisole"), (r"\bbra and knickers\b", "bra and knickers set"),
    # facial
    (r"\b(she|he|they|the (?:wo)?man|the (?:girl|guy|person))\s+(is|was|were|are) beaming\b", r"\1 \2 smiling broadly"),
    (r"\bkissy face selfie\b", "selfie with puckered lips"), (r"\bpulls? a kissy face\b", "pulls a puckered-lips face"), (r"\b(?:a )?kissy face\b", "puckered lips"), (r"\blip bite\b", "bite of the lower lip"),
    (r"\bbiting (her|his|their) lip\b", r"biting \1 lower lip"), (r"\b(bites?|bit) (her|his|their) lip\b", r"\1 \2 lower lip"),
    (r"\bpuppy eyes\b", "sad, pleading eyes"), (r"\bhalf closed eyes\b", "half-lidded eyes"),
    (r"\bflushed (cheeks?|face)\b", r"warm, pink \1"), (r"\b(her|his|their) face (is|was) flushed\b", r"\1 face \2 warm and pink"),
    (r"\b(she|he|they)\s+blushes\b", r"\1 goes pink"), (r"\b(she|he|they)\s+blushed\b", r"\1 went pink"),
    (r"\b(she|he|they)\s+(is|was) blushing\b", r"\1 \2 going pink"), (r"\beyes rolled back\b", "eyes rolled back in pleasure"),
    # body
    (r"\bthicc\b", "curvy with fuller hips and thighs"), (r"\bpear[ -]shaped (woman|girl|figure|body)\b", r"hip-heavy, pear-shaped \1"),
    (r"\b(?:an? )?apple[ -]shaped (woman|girl|figure|body)\b", "a waist-heavy, apple-shaped \\1"), (r"\brectangle (body|shape|figure)\b", r"straight up-and-down \1"),
    (r"\bbuff (man|woman|guy|lad|body)\b", r"muscular \1"), (r"\b(is|looks|looking) buff\b", r"\1 muscular"),
    (r"\bgym bunny\b", "very athletic, gym-going figure"), (r"\bsoft (body|figure|tummy|belly)\b", r"soft, rounded \1"),
    (r"\bfull[ -]figured\b", "curvy, fuller-figured"), (r"\bbbw\b", "plus-size, curvy woman"),
    (r"\bstacked (woman|girl|body)\b", r"large-busted \1"), (r"\b(she|the woman) is stacked\b", r"\1 is large-busted"),
    (r"\bflat[ -]chested\b", "small-breasted"), (r"\bmom bod\b", "soft post-pregnancy figure"), (r"\bdad bod\b", "soft middle-aged figure"),
    (r"\bbubble butt\b", "round, lifted bottom"), (r"\bthick thighs\b", "full thighs"),
    # slang that only means something with its neighbour
    (r"\b(?:got|has|have) (?:the |some |mad |clean |fresh )?drip\b", "is in stylish streetwear"), (r"\b(?:with|got|clean|fresh|some|in) (?:the |some |his |her )?drip\b", "in stylish streetwear"), (r"\bdripped out\b|\bdrippy\b", "in stylish streetwear"), (r"\biced out\b", "covered in diamond jewellery"),
    (r"\b(new|fresh|clean|white|black|red|his|her|some) (?:creps|kicks)\b", r"\1 sneakers"), (r"\bfit check\b", "full outfit photo in a mirror"), (r"\b(her|his|the|a|clean|new) fit\b(?=\s*(?:$|[,.]|is\b|and\b))", r"\1 outfit"),
    (r"\b(y2k)(?: aesthetic| style| vibes?)?\b", "early 2000s style"), (r"\bold (?:skool|school)\b", "retro"), (r"\bback in the day\b", "in an old photograph"),
    (r"\b((?!good|bad|the|some|with|and|of|nice|cool|these|those|such)[a-z]{3,}) vibes?\b", r"\1 atmosphere"), (r"\b(?:good|nice) vibes?\b", "a happy, relaxed atmosphere"), (r"\bvibing\b", "relaxing happily"), (r"\bvibey\b", "atmospheric"),
    (r"\bchillin[g']?(?: out)?\b(?! (?:effect|scream|story|tale))", "relaxing"), (r"\bgetting (?:lit|turnt)\b|\bturnt\b", "partying"), (r"\bgoing (?:ham|mental|mad|nuts|wild)\b", "moving with wild energy"), (r"\bcracking up\b|\bin stitches\b|\bpissing (?:him|her|them)sel(?:f|ves)\b|\bdying of laughter\b", "laughing hard"),
    (r"\bbawling (?:her|his|their) eyes out\b|\bballing (?:her|his|their) eyes out\b", "crying hard"), (r"\bface palm(?:ing)?\b", "covering the face with one hand"), (r"\bresting bitch face\b|\brbf\b", "a blank, unimpressed expression"), (r"\bpulling a (?:silly )?face\b", "making a silly face"),
    (r"\bflipping the bird\b", "raising the middle finger"), (r"\bthrowing (?:up )?(?:gang|peace) signs?\b", "making a hand sign"), (r"\b(?:a |the )?duck ?face\b", "pouting lips"), (r"\bmanspread(?:ing)?\b", "sitting with knees wide apart"),
    (r"\bdecked out\b", "fully dressed"), (r"\bdolled up\b|\bglammed up\b|\bglam(?:med)?\b", "in glamorous make-up and evening clothes"), (r"\bsuited and booted\b|\bsuited (?:up|n booted)\b", "in a smart suit and polished shoes"), (r"\bdressed to the nines\b", "in elegant formal clothes"),
    (r"\b(is|looks?|looking|he's|she's) (?:hench|ripped|shredded|jacked|hulked)\b(?! (?:jeans|shirt|clothes|trousers|shorts|top|t-?shirt|dress))", r"\1 very muscular"), (r"\b(is|looks?|looking) (?:knackered|shattered|cream crackered|pooped|wiped out)\b", r"\1 exhausted"), (r"\b(is|looks?|looking) (?:chuffed|buzzing|made up|stoked|gassed)\b", r"\1 delighted"),
    (r"\b(is|looks?|looking) (?:gutted|bummed)\b", r"\1 very disappointed"), (r"\b(is|looks?|looking) (?:mardy|narky|vexed|salty|raging|fuming|pissed off)\b", r"\1 annoyed"), (r"\b(is|looks?|looking) (?:gobsmacked|shook|flabbergasted)\b", r"\1 astonished"),
    (r"\b(?:bare|loads of|loadsa|tonnes of|tons of|a ton of|shed ?loads of|oodles of|heaps of|bags of) (?=[a-z]+s\b|people)", "many "), (r"\b(?:sick|dope|fire|banging|mint|peak|wicked|mental|insane|epic) (car|outfit|jacket|view|photo|picture|shot|trainers|sneakers|tattoo|bike|motorbike)\b", r"stunning \1"),
    (r"\b(?:his|her|the|a|my|new) whip\b(?=\s*(?:$|[,.]|on\b|in\b|outside\b|parked\b))", "a luxury car"), (r"\bon (?:his|her|their|the) (?:moped|ped)\b", "on a moped"), (r"\bpopping a wheelie\b", "riding on the back wheel with the front wheel in the air"),
    (r"\bgolden arches\b", "fast-food restaurant"), (r"\bcheeky (nando'?s|pint|selfie|smile|grin)\b", r"\1"), (r"\bselfy\b|\bself ie\b", "selfie"), (r"\bface ?time(?:ing)?\b", "video calling on a phone"),
    (r"\b(blonde|brunette|ginger|fit|pretty|gorgeous|posh) bird\b|\bbird (?=in (?:a|her) (?:bikini|dress|skirt|top|coat))", lambda m: (m.group(1) + " woman") if m.group(1) else "woman "), (r"\b(in|on|with|of|at|from|and|over) there (?=(?:own |new |little )?(?:kitchen|house|garden|car|hands?|arms?|heads?|faces?|hair|bed|bedroom|clothes|room|phones?|home|dog|kids|table|sofa|boat)\b)", r"\1 their "),
    (r"(?:,?\s*\b(?:please|pls|plz)|,\s*(?:thanks|thank you|thx|cheers))\s*[.?!]*\s*$", ""),
    (r"\b(make|give|put|let|get|show|have|turn|dress) em\b", r"\1 them"), (r"\b(says?|shouts?|lets?) lets\b", r"\1 let's"),
    # filler that says nothing about the picture
    (r"^\s*(?:(?:(?:yo+|oi|ok(?:ay)?|hey|hi|hiya|basically|erm+|um+|uh+)\b[,.!]?|(?:right|so|like|well|alright|ah+|now then)\b,)\s+)+(?=\w)", ""), (r"(?<!my )(?<!his )(?<!her )(?<!the )\b(?:bruv|bruh|bro|blud|fam|innit|init|lol|lmao|lmfao|rofl|tbh|ngl|imo|imho|fr fr|no cap|on god|deadass|smh|ikr|if you know what i mean|you know what i mean|you get me|know what i'?m saying|if that makes sense)\b(?!\s+(?:is|are|and|in|on|with|holding|sitting|standing))[,.!]?", ""),
    (r"\b(?:i want you to|i need you to|can (?:you|u|ya) (?:please |pls |plz )?(?:just )?|could you (?:please )?(?:just )?|would you (?:please )?|i'?d like (?:you )?to|pls|plz)\b\s*(?=(?:make|put|change|add|remove|turn|give|take|have|show|get|create|generate|draw|swap|replace|do|edit|move|zoom|keep)\b)", ""),
    (r"\b(?:sort of|kind of|kinda|sorta)\s+(?=[a-z]+(?:y|ish|ed|ing)?\b)", "slightly "), (r"\b(?:hella|mad|proper|well|dead|super duper|extra) (?=(?:big|small|long|short|tall|dark|bright|happy|sad|angry|old|young|cold|hot|fast|slow|clean|dirty|shiny|curly|wet|cute|scary|funny|posh|fancy|colou?rful|messy)\b)", "very "),
]

# ------------------------------------------------------------------ 2. single words
WORDS = {}
# real words, names and other meanings that must never be replaced
_NOT = set("barf nigh cloves cloths kitty snug mobile couch bunny tv chaps necking den v wat baltic nippy budgies barnet bobby kid kids threads-up dem moby chang".split())


def _w(to, words):
    for x in words.split():
        if x not in _NOT:
            WORDS[x] = to


for _to, _ws in (
    ("having", "avin avvin havin"), ("chatting", "nattering"), ("chat", "natter"), ("has", "haz"), ("something", "somefink sumfin sumfink"), ("nothing", "noffink nuffink nuffin"), ("thinking", "finkin finking"),
    ("mother", "muvver"), ("brother", "bruvver"), ("should", "shud"), ("would", "wud"), ("more", "moar"), ("make", "mak"), ("supposed", "sposed"), ("going", "goin"), ("seen", "sene"), ("wider", "widder"),
    ("separate", "seperate seprate"), ("breakfast", "brekfast brekkie brekky"), ("elephant", "elefant elifant"), ("clean", "clense"), ("blur", "blurr"), ("crooked", "squiff squiffy skewiff"),
    ("bricklayer", "brickie"), ("postman", "postie"), ("gift", "pressie prezzie"), ("toilet", "lav karsey khazi"), ("cardigan", "cardi"), ("chocolate", "choccy chocky"), ("potatoes", "spuds taters"),
    ("huge", "ginormous humongous"),
    # text-speak
    ("you", "u yu yoo"), ("your", "ur yr youre"), ("please", "plz pls plss pleez pleaze plees"), ("people", "ppl peeps ppls peaple poeple peple pepole"), ("picture", "pic piccy picutre picure pictur pitcure pickture"), ("pictures", "pics piccies pictres"), ("photo", "foto phote photoo fotoh"),
    ("photos", "fotos"), ("video", "vid vidd vidoe vedio viddeo vidio"), ("background", "bg bckground backgrnd bckgrnd backround bakground backgrund backgroud"), ("because", "cuz coz cus bcuz bcos becuz becos becuase becouse beacuse"), ("with", "wiv wif wid wth whith wiht"),
    ("without", "wivout widout witout withot"), ("through", "thru threw-out"), ("though", "tho"), ("tomorrow", "tmrw tmr tomoz 2moro tomorow"), ("tonight", "tonite 2night"), ("night", "nite nyt nyte nightt nigh"), ("right", "rite ryt"), ("light", "lite lyt lihgt ligth"), ("lights", "lites ligths"),
    ("what", "wot wat whut"), ("was", "woz wos wuz"), ("want to", "wanna wana"), ("going to", "gonna gunna gona"), ("got to", "gotta gota"), ("give me", "gimme gimmie"), ("let me", "lemme"), ("do not know", "dunno"), ("is not", "aint ain't"), ("the", "da teh hte tge th"), ("this", "dis thsi tihs"), ("that", "dat tht taht"),
    ("them", "dem"), ("then", "den thn"), ("they", "dey thay"), ("there", "dere ther"), ("and", "n nd adn anf amd"), ("of", "ov"), ("is", "iz"), ("have", "hav hve"), ("here", "ere"), ("her", "hur hr"), ("like", "liek lyk lke"), ("just", "jus jst juss"), ("something", "summat sumfin sumthing somethin sumthin smth"),
    ("nothing", "nuffin nuthin nuffing nowt"), ("anything", "anyfing owt"), ("everything", "everyfing evrything"), ("think", "fink"), ("thing", "fing"), ("mouth", "mouf"), ("teeth", "teef"), ("bath", "barf"), ("birthday", "bday birfday b-day"), ("three", "free-e thre"), ("little", "lil likkle lickle litle"), ("know", "kno"),
    ("looking", "lookin lukin lookng loking"), ("look", "luk lok"), ("looks", "luks"), ("nice", "nyc nise"), ("favourite", "fave"), ("definitely", "deffo defo definately"), ("obviously", "obvs"), ("probably", "prolly probs"), ("seriously", "srsly"), ("between", "btwn inbetween"), ("very", "v vry"), ("about", "abt"), ("around", "arnd aroud"),
    # people
    ("man", "bloke geezer fella dude feller chap blokey lad"), ("men", "blokes geezers fellas dudes chaps lads mandem"), ("woman", "gal lass gyal womman women's-one womn woamn"), ("women", "gals lasses galdem wimmin"), ("girl", "gurl gurlie grl lassie"), ("child", "bairn"), ("girls", "gurls"), ("girlfriend", "gf"), ("boyfriend", "bf"), ("best friend", "bff bestie"),
    ("friends", "mates m8s palz"), ("friend", "mate pal"), ("wife", "missus wifey"), ("mum", "mam mumsy"), ("grandmother", "nan nana nanna granny grandma gran"), ("grandfather", "grandad granddad grandpa gramps"), ("baby", "bubba bubs"), ("child", "kiddo kiddie kid"), ("children", "kiddies kids kidz"), ("police officer", "copper bobby popo"), ("police officers", "coppers feds"), ("brother", "bruvva"), ("sister", "sis"),
    # clothes and things
    ("sneakers", "trainers trainies creps sneaks"), ("sweater", "jumper jumpa"), ("sunglasses", "sunnies sunglases"), ("glasses", "specs glases"), ("rubber boots", "wellies wellingtons"),     ("clothes", "garms cloths cloves clotes threads-up"), ("clothing", "clobber"), ("umbrella", "brolly umbrela umberella"), ("cigarette", "ciggie ciggy cig rollie ciggerette cigarete"), ("cigarettes", "ciggies cigs"),
    ("sofa", "settee couch"), ("television", "telly tv"), ("truck", "lorry"), ("trucks", "lorries"), ("bathroom", "loo lavvy"), ("potato chips", "crisps"), ("sandwich", "sarnie sandwhich sarny"), ("drink", "bevvy bev"), ("drinks", "bevvies"), ("beers", "tinnies"), ("phone", "fone mobile moby phne"), ("balcony", "balcany"), ("barbecue", "bbq barbie-q"), ("motorbike", "motobike"), ("bicycle", "pushbike"), ("university", "uni"),
    ("jewellery", "bling jewelery jewlery"), ("swimming trunks", "budgies"), ("hairstyle", "barnet hairdo"), ("tattoos", "tats"), ("tattoo", "tat tatoo tattoe tatto"), ("moustache", "tash mustache"), ("puppy", "pupper pup"), ("dog", "doggo doggy doggie pooch"), ("dogs", "doggos doggies"), ("cat", "kitty moggy"), ("rabbit", "bunny"), ("football", "footy footie"), ("breakfast", "brekkie brekky"),
    # looks
    ("elegant", "posh classy swanky"), ("luxurious", "bougie boujee boujie"), ("dirty", "manky minging grotty mucky"), ("beautiful", "beutiful beautifull butiful beautful gorge gorgeos"), ("attractive", "peng leng"), ("astonished", "gobsmacked"), ("delighted", "chuffed"), ("exhausted", "knackered"), ("very muscular", "hench"), ("cosy", "comfy snug cozy"),     ("cold", "nippy baltic"), ("penniless", "skint"), ("raining", "chucking-it-down pissing-it-down"),
    ("slightly", "kinda sorta"), ("a lot of", "lotsa lotta"), ("stunning", "jawdropping"), ("smiling", "cheesing smilling smileing smilin"), ("running away", "legging-it"), ("eating", "munching scoffing nomming eatin"), ("drinking", "sippin swigging necking downing drinkin drinkng"), ("sleeping", "kipping snoozing napping"), ("shouting", "hollering"), ("crying", "bawling blubbing"), ("smoking", "vapin-smoke"), ("dancing", "boogieing raving skanking danceing"),     ("spreading", "spreding speading"), ("cheeks", "cheaks"), ("squatting", "squating squattng"), ("iphone", "ipone ifone"), ("claymation", "claymaton"), ("hyperrealistic", "hyperrealistic"),
    # the typos that turn up most in prompts
    ("leaning", "leening leanin"), ("leather", "lether leathr"), ("front", "frunt fornt"), ("horse", "hourse hores"), ("skateboard", "skatebord skatboard"), ("sitting", "sitin"), ("kneeling", "neeling kneelin"), ("umbrella", "unbrella"), ("cold", "cowld"),
    ("wearing", "waring wering wairing waering wearin wareing"), ("holding", "holdin hloding holing holdng"), ("sitting", "sittin siting sittign stting"), ("standing", "standin stading standng"), ("walking", "walkin wakling"), ("facing", "faceing facin"), ("camera", "camra camara cammera cemera camer"), ("orange", "orang oragne ornage"), ("purple", "purpel purpal"), ("yellow", "yello yelow yellw"), ("white", "wite whte whit"), ("black", "blak blck balck"),
    ("green", "grean gren"), ("brown", "broun brwn"), ("grey", "gery"), ("colour", "culler coulour colur coller-of"), ("realistic", "realistc relistic realstic realisitc reelistic"), ("shirt", "shrt shert shrit"), ("trousers", "trowsers trousrs"), ("jacket", "jaket jackit jaccet"), ("dress", "dres drss"), ("necklace", "neclace necklase neckless"), ("shoulder", "sholder shoulda sholdier"), ("shoulders", "sholders"), ("beach", "beech-side beatch"), ("kitchen", "kichen kitchin"), ("mirror", "miror mirrow"),
    ("restaurant", "resturant restraunt restaraunt"), ("building", "biulding bilding"), ("mountain", "mountin moutain"), ("mountains", "mountins moutains"), ("flower", "flowwer"), ("flowers", "flowrs"), ("water", "watter"), ("remove", "remov removee rmove"), ("change", "chnge chang"), ("replace", "replase repalce"), ("same", "sme saem"), ("behind", "behide behnd"), ("beside", "besid"), ("straight", "strait-on straght strate"), ("laughing", "laffing larfing laughin"), ("laugh", "laff larf"), ("professional", "proffesional profesional"),
    ("cigar", "cigaar"), ("guitar", "gitar guiter"), ("bottle", "bottel botle"), ("coffee", "cofee coffe coffy"), ("chocolate", "choclate"), ("christmas", "chrismas cristmas"), ("christmas tree", "xmas-tree"), ("lightning", "lightening-bolt"), ("cinematic", "cinamatic cinimatic"), ("different", "diffrent diferent"), ("expression", "expresion"), ("position", "posistion positon"), ("clear", "cleer"), ("surprised", "suprised surprized"), ("angry", "angery"), ("tongue", "tounge tonge tung"), ("eyebrows", "eyebrow's eyebrowse"),
):
    _w(_to, _ws)

# what a guess may land on: common words in picture and video prompts (nothing else is ever guessed)
TARGETS = set("""horse front skateboard surfboard statue balloon balloons wooden metal picnic castle tractor lighthouse snowman pumpkin woman person people couple family friend crowd hair blonde brunette curly straight braids ponytail fringe beard moustache freckles wrinkles eyebrows eyelashes lipstick makeup shoulder shoulders elbow
fingers stomach waist ankle expression smiling laughing crying frowning surprised angry serious confident relaxed excited holding wearing sitting standing kneeling lying walking running jumping dancing swimming climbing driving riding
cooking eating drinking reading writing typing texting talking singing playing painting sleeping stretching leaning bending reaching pointing waving hugging kissing looking facing staring turning carrying throwing catching pushing
pulling opening closing pouring lifting jacket jumper sweater cardigan hoodie shirt blouse trousers jeans shorts skirt dress uniform raincoat coat scarf gloves helmet beanie sunglasses glasses necklace earrings bracelet watch handbag
backpack sneakers trainers sandals slippers leather denim velvet cotton linen striped floral sparkly kitchen bedroom bathroom lounge hallway garden balcony rooftop office classroom library hospital restaurant supermarket station airport
street village countryside mountain mountains forest jungle desert beach island river waterfall bridge castle church museum stadium window curtains mirror wooden marble concrete carpet blanket pillow cushion candle fireplace chandelier
umbrella bottle glass coffee chocolate sandwich burger pizza banana strawberry pineapple orange purple yellow silver golden turquoise burgundy crimson emerald midnight morning afternoon evening sunset sunrise daylight moonlight lightning
raining snowing cloudy stormy foggy windy sunny shadow shadows reflection lighting bright camera portrait landscape background foreground picture photograph realistic cinematic vintage cartoon painting watercolour illustration poster
detailed blurry sharp colourful monochrome remove replace change behind beside between underneath around towards through different another exactly natural beautiful elegant professional guitar piano violin football basketball bicycle motorbike
helicopter aeroplane computer laptop telephone headphones newspaper magazine flowers sunflower butterfly elephant giraffe penguin dolphin squirrel hedgehog dinosaur dragon astronaut firefighter policeman waitress businessman grandmother
grandfather toddler teenager brother sister daughter husband slowly quickly suddenly gently whispering shouting clapping footsteps thunder traffic""".split())
BLOCK = re.compile(r"^(?:loli|shota|lolita)\w*$", re.I)      # never looked up or guessed at

_KNOWN = None


def known():
    """Real words (one list, read once). Without the file nothing is guessed."""
    global _KNOWN
    if _KNOWN is None:
        try:
            with open(os.path.join(_HERE, "deps", "words_known.txt"), encoding="utf-8") as f:
                _KNOWN = frozenset(f.read().split()) | TARGETS
        except OSError:
            _KNOWN = frozenset()
    return _KNOWN


def _sound(w):
    """How a word sounds, roughly: 'fotograff' and 'photograph' give the same."""
    for a, b in (("ph", "f"), ("ght", "t"), ("wh", "w"), ("kn", "n"), ("wr", "r"), ("tch", "ch"), ("dge", "j"), ("ck", "k"), ("qu", "kw"), ("x", "ks"), ("sch", "sk"), ("tion", "shn"), ("sion", "shn"),
                 ("ou", "u"), ("ow", "u"), ("ea", "e"), ("ee", "e"), ("ie", "e"), ("ei", "e"), ("ai", "a"), ("ay", "a"), ("oa", "o"), ("au", "o"), ("z", "s")):
        w = w.replace(a, b)
    w = re.sub(r"c(?=[eiy])", "s", w).replace("c", "k")
    w = re.sub(r"(.)\1+", r"\1", w)
    w = re.sub(r"(?<=.)e$", "", w)
    return w[:1] + re.sub(r"[aeiouy]", "", w[1:])


def _dist(a, b, most):
    """Edits between two words (a swap of neighbours counts as one), or most+1."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            v = min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y))
            if prev2 is not None and j > 1 and x == b[j - 2] and a[i - 2] == y:
                v = min(v, prev2[j - 2] + 1)
            cur.append(v)
        if min(cur) > most:
            return most + 1
        prev2, prev = prev, cur
    return prev[-1]


def _real(w):
    """A real word the list lacks: a known word with an ending, or two known words joined (neck+line)."""
    K = known()
    for end in ("s", "es", "ed", "ing", "er", "ers", "ly", "y", "ish", "less", "ness", "like", "en", "ens", "ened", "ening", "est", "able", "ment", "ful"):
        stem = w[:-len(end)]
        if w.endswith(end) and len(stem) >= 4 and (stem in K or stem + "e" in K or (stem[-1:] == stem[-2:-1] and stem[:-1] in K) or (stem.endswith("i") and stem[:-1] + "y" in K)):
            return True
    return any(w[:i] in K and w[i:] in K for i in range(4, len(w) - 3))


_CACHE = {}


def _guess(w):
    """The one clear picture word for an unknown word, or ''."""
    if w in _CACHE:
        return _CACHE[w]
    best = []
    if len(w) >= 5 and not BLOCK.match(w):
        most = 2 if len(w) >= 8 else 1
        snd = _sound(w)
        for t in TARGETS:
            if len(t) < 5 or t[0] != w[0] and _sound(t)[:1] != snd[:1]:
                continue
            d = _dist(w, t, most)
            if d <= most:
                best.append((d, t))
            elif len(snd) >= 4 and _sound(t) == snd and abs(len(t) - len(w)) <= 3:
                best.append((most + 0.5, t))
        best.sort()
        if len(best) > 1 and best[0][0] == best[1][0]:
            best = []                                  # two equally good answers: leave it alone
    out = _CACHE[w] = best[0][1] if best else ""
    return out


_SPOKEN = re.compile(r"\b(?:say(?:s|ing)?|said|shout(?:s|ing)?|whisper(?:s|ing)?|yell(?:s|ing)?|scream(?:s|ing)?|ask(?:s|ing)?|repl(?:ies|ying)|read(?:s|ing)|sings?|singing|with the (?:words?|text)|written)\b[:,]?\s+"
                     r"(?!to\b|that\b|something|nothing|about|her\b|his\b|it\b|the\b|an\b)[^.!?\n,]+?(?=\s+(?:and (?:then|she|he|they|waves|walks|smiles|laughs)|while|as|then|before|to (?:her|him|them|the|a))\b|\s*(?:,?\s*(?:with|wiv|wif|and|plus|n)\s+(?:[\w-]+\s+){0,4}?(?:music|soundtrack)\b|(?:with|wiv|wif|in) (?:an?|his|her|their|the)\b)|[.!?\n,]|\s*$)", re.I)
_KEEP = re.compile(r"[\"“][^\"“”]{1,300}[\"”]|<[^<>]{1,40}>|\b\w*\d\w*\b(?<!\b[248])(?<!\b4s)|@\w+|https?://\S+", re.S)
_COP_ACT = r"arresting|carrying|chasing|crouching|cycling|directing|drinking|eating|gesturing|holding|kneeling|laughing|leaning|looking|nodding|patrolling|pointing|questioning|radioing|riding|running|searching|signalling|sitting|smiling|standing|talking|walking|watching|waving|shouting"
_COPPER = re.compile(r"\bcopper\b", re.I)
_GUARD = re.compile(r"\b(?:tech|technical|computer|laptop|phone|camera|kit|build|job|project|engine|car|machine|product|printer|pc) specs\b|\bspecs (?=(?:for|of|sheets?|lists?)\b)|\bclobber (?=(?:him|her|them|me|us|it|the|a|an)\b)|(?<=\bin profile )pics?\b", re.I)
_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’]*(?:-[A-Za-z]+)*")
_PH = [(re.compile(a, re.I), b) for a, b in PHRASES]


def _one(m, text):
    w = m.group(0)
    low = w.lower().replace("’", "'")
    start = m.start() == 0 or bool(re.search(r"[.!?\n:]\s*$", text[:m.start()]))
    named = w[0].isupper() and not start and not w.isupper()            # "Dre", "Mia": a name, not a slip
    if named or BLOCK.match(low):
        return w

    def like(x):
        return x[:1].upper() + x[1:] if w[0].isupper() and start else x
    if low == "da" and re.match(r"\s+vinci\b", text[m.end():], re.I):
        return w
    if low == "doggy" and re.match(r"\s+(?:position|style)\b", text[m.end():], re.I):
        return w                                          # "in the doggy position" from a phrase, not "dog"
    if low == "n" and not (re.search(r"\w\s+$", text[:m.start()]) and re.match(r"\s+\w", text[m.end():])):
        return w
    if low in WORDS and not (w.isupper() and len(w) > 1 and not text.isupper()):
        return like(WORDS[low])
    K = known()
    short = low.rstrip("'")
    if K and len(short) >= 5 and short.endswith("in") and short + "g" in K and short not in ("basin", "resin", "rosin", "again", "begin", "login"):
        return like(short + "g")                                        # takin, runnin', smokin
    if re.search(r"([a-z])\1\1", low):                                # sooooo, reallllly, loooong
        for rep in (r"\1", r"\1\1"):
            x = re.sub(r"(.)\1{2,}", rep, low)
            if x in K or x in WORDS or x in ("so", "no", "hi", "up", "go", "oh"):
                return like(WORDS.get(x, x))
    if not K or low in K or len(low) < 3 or "-" in low:
        return w
    if low in ("womans", "mans", "girls", "boys", "ladys") and re.match(r"\s+(?:hair|face|head|hand|hands|arm|arms|eyes|dress|shirt|top|skirt|jacket|clothes|outfit|body|legs?|feet|hat|glasses|skin|lips|mouth)\b", text[m.end():], re.I):
        return like({"womans": "woman's", "mans": "man's", "girls": "girl's", "boys": "boy's", "ladys": "lady's"}[low])
    if low.endswith("'s") or "'" in low:
        return w
    if low + "s" in ("womans", "mans"):
        return w
    g = "" if _real(low) else _guess(low)
    return like(g) if g else w


# a prompt in another language is not bad English
_FOREIGN = re.compile(r"(?i)(?<![\w'])(?:una?|el|los|las|del|con|por|que|para|en la|une|des|les|dans|avec|sur|et|est|qui|der|die|das|den|und|mit|ein|eine|einem|auf|ist|im|uma|com|em|na|della|nel|che|sulla|di|het|een|op|met|och|med)(?![\w'])")
_ENGLISH = re.compile(r"(?i)(?<![\w'])(?:the|a|an|and|with|in|on|of|is|her|his|she|he|to|at|da|wiv)(?![\w'])")


def _other_language(t):
    f = len(_FOREIGN.findall(t))
    return f >= 2 and f > len(_ENGLISH.findall(t))


def plain_english(text):
    """The same request in plain English. Text that is already fine comes back exactly as it was."""
    t = text or ""
    if not re.search(r"[A-Za-z]", t) or len(t) > 6000 or _other_language(t):
        return t
    kept = []

    def hide(m):
        if m.group(0) in ("2", "4", "8"):
            return m.group(0)
        kept.append(m.group(0))
        return "\x01%s\x01" % chr(0xE000 + len(kept) - 1)

    def _copper(m):
        b, a = t[:m.start()], t[m.end():]
        if re.match(r" (?:(?:%s))\b" % _COP_ACT, a, re.I):
            return m.group(0)
        if re.match(r" and (?:gold|brass|silver|bronze|nickel|zinc|tin|steel|iron|black|white|red|blue|green|grey|gray|colou?red)\b", a, re.I):
            return hide(m)
        if re.match(r" is (?:shiny|polished|dull|tarnished|bright|gleaming|hammered|matte|matt)\b", a, re.I):
            return hide(m)
        det = re.search(r"(?:\x01.\x01|\b(?:a|an|the|this|that|two|three|four|five|six|seven|eight|nine|ten)) $", b, re.I)
        if det and (re.match(r" (?:and|with|who|is|on|at|by|in|near)\b", a, re.I) or re.match(r"\s*(?:[.,!?]|$)", a)):
            return m.group(0)
        return hide(m)

    def hide_spoken(m):
        # the verb stays; what is said or written is nobody's business to correct
        v = re.match(r"(?:with the (?:words?|text)|\w+)[:,]?\s+", m.group(0), re.I)
        kept.append(m.group(0)[v.end():])
        return v.group(0) + "\x01%s\x01" % chr(0xE000 + len(kept) - 1)
    had = t
    first = [("b4|gr8|l8r?|2gether|2day|2nite|2moro|2night|sum1|some1|every1|any1|no1|m8s?|rule34|r18|y2k")]
    t = re.sub(r"(?i)\b(%s)\b" % first[0], lambda m: "\x02" + "".join(chr(0xF000 + ord(c)) for c in m.group(0)) + "\x02", t)
    t = _KEEP.sub(hide, t)
    t = _COPPER.sub(_copper, t)
    t = _GUARD.sub(hide, t)
    t = re.sub("\x02([^\x02]+)\x02", lambda m: "".join(chr(ord(c) - 0xF000) for c in m.group(1)), t)
    t = _SPOKEN.sub(hide_spoken, t)
    tidy0 = t
    for rx, to in _PH:
        t = rx.sub(to, t)
    src = t
    t = _TOKEN.sub(lambda m: _one(m, src), src)
    if t != tidy0:
        t = re.sub(r"[ \t]{2,}", " ", re.sub(r"(?<=\w)\s+([,.!?])(?=\s|$)", r"\1", t))
    t = re.sub(r"\b(a|an|the) (?:a|an|the) (?=\w)", r"\1 ", t)
    if t != had:                                       # "a brolly" -> "an umbrella"
        t = re.sub(r"\b([Aa]) (?=(?:umbrella|elephant|elegant|electrician|angry|old|orange|apple|exhausted|annoyed|attractive)\b)", r"\1n ", t)
    for _ in range(2):
        t = re.sub("\x01(.)\x01", lambda m: kept[ord(m.group(1)) - 0xE000], t)
    t = t.strip(" ,") if t != had else t
    return t or had


_SMALL = set("the with and to of for you your please this that them they there is at in on night light lights through because without was what want going something just have man".split()) - {"man"}


def changes(before, after, most=4):
    """['bloke = man', ...] for the 'Understood' line: what was read differently."""
    import difflib
    a, b = re.findall(r"[\w'&/]+", before or ""), re.findall(r"[\w'&/]+", after or "")
    out = []
    pairs = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [x.lower() for x in a], [x.lower() for x in b], autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 <= 6 and j2 - j1 <= 10:
            # neighbours changed together ("da settee wiv") are told apart by what each word becomes by itself
            while i1 < i2 and i2 - i1 > 1:
                one = re.findall(r"[\w'&/]+", plain_english(a[i1]))
                if one and [w.lower() for w in one] == [w.lower() for w in b[j1:j1 + len(one)]]:
                    pairs.append((a[i1], " ".join(one)))
                    i1, j1 = i1 + 1, j1 + len(one)
                else:
                    break
            while i2 - i1 > 1:
                one = re.findall(r"[\w'&/]+", plain_english(a[i2 - 1]))
                if one and j2 - len(one) >= j1 and [w.lower() for w in one] == [w.lower() for w in b[j2 - len(one):j2]]:
                    pairs.append((a[i2 - 1], " ".join(one)))
                    i2, j2 = i2 - 1, j2 - len(one)
                else:
                    break
            if i1 < i2 and j1 < j2:
                pairs.append((" ".join(a[i1:i2]), " ".join(b[j1:j2])))
    for x, y in pairs:
        if x.lower() != y.lower():
            if y.lower() in _SMALL:                                    # nor is "da" = "the"
                continue
            if _dist(x.lower(), y.lower(), 2) > 2 or len(x) <= 3:       # small typos aren't news
                out.append("%s = %s" % (x, y))
    return out[:most]
