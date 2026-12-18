<p align="center">
  <img src="app/static/icon-192.png" width="96" alt="Comfy Studio logo">
</p>

<h1 align="center">Comfy Studio</h1>

<p align="center">
  <b>Type it. Change it. Make it yours.</b><br>
  A clean, simple app for ComfyUI. It makes and edits AI pictures and videos on your own PC.
</p>

<p align="center">
  <a href="https://github.com/AjCozie123/ComfyStudio/releases/latest"><b>Download</b></a> ·
  <a href="#install">Install</a> ·
  <a href="#your-first-picture">First picture</a> ·
  <a href="#models-and-what-they-need">Models</a> ·
  <a href="#nodes">Nodes</a> ·
  <a href="#if-something-goes-wrong">Help</a>
</p>

<p align="center">
  <a href="https://raw.githubusercontent.com/AjCozie123/ComfyStudio/media/comfy-studio-showreel.mp4"><img src="https://raw.githubusercontent.com/AjCozie123/ComfyStudio/media/preview.webp" width="800" alt="Typing an edit in Comfy Studio, then quick before and after examples"></a>
</p>

<p align="center">
  <a href="https://raw.githubusercontent.com/AjCozie123/ComfyStudio/media/comfy-studio-showreel.mp4"><b>Download the full video</b></a> (2 min 43 s, with music, 10 MB)
</p>

![The Create page, with recent pictures behind the prompt box](docs/create.jpg)

I built Comfy Studio because I love what ComfyUI can do, but not everyone wants to work with a screen full of nodes.
You type what you want in plain words, pick a model and press the arrow. ComfyUI does the heavy work in the background.

**It's still early.** It's been out for a little while, and there's a lot I'm still working on. Some things will break, and
some models do a better job than others. If something goes wrong, please [open an issue](https://github.com/AjCozie123/ComfyStudio/issues).

## What it can do

| | |
|---|---|
| **Make pictures** | Describe what you want. Short prompts are fine, because Auto fills in what's missing. |
| **Edit pictures** | Add a photo and say what to change: "make it night time", "give her a green coat". |
| **Make videos** | From words, from a picture, or scene by scene. Each sentence becomes a scene. |
| **Use several pictures** | Bring in a person, an outfit, an object or a place from other photos. |
| **Inpaint** | Paint over one part and only that part changes (MiniMax H3). |
| **Swap a character** | Put someone from one picture into another, keeping the pose and the place. |
| **Choose the camera** | Angle, shot size, position and lens. |
| **Auto or Manual** | Auto picks the settings. Manual shows every step, if you like full control. |
| **Keep everything together** | The Library holds all you make, with before and after for every edit. |
| **Add your own workflow** | Upload a ComfyUI workflow and use it with the same simple controls. |

### One sentence, one change

| Before | After |
|:---:|:---:|
| ![A red convertible on a coast road at golden hour](docs/car_before.jpg) | ![The same car at night in the rain with its headlights on](docs/car_after.jpg) |
| | *"make it night time in the rain, with the headlights on"* (MiniMax H3) |
| ![A man in a navy jumper in a kitchen](docs/knight_before.jpg) | ![The same man wearing knight's armour](docs/knight_after.jpg) |
| | *"Change his outfit to a shiny medieval knight armour, keep his face"* (a community version of Krea 2) |

## What you need

| | |
|---|---|
| **Windows** | Windows 10 or 11, 64-bit. |
| **Graphics card** | An NVIDIA card with 8 GB of video memory or more is best. |
| **Memory** | MiniMax H3 and LTX video want about 32 GB. The other models need less. |
| **Disk space** | Models are big. Allow 13 to 65 GB for each one you pick. An SSD helps a lot. |
| **ComfyUI** | [ComfyUI Desktop](https://www.comfy.org/download) (easiest) or [ComfyUI Portable](https://github.com/comfyanonymous/ComfyUI/releases). Keep it up to date. |
| **Python 3.12** | Don't have it? The installer offers to add it for you. |

The examples on this page were made on an RTX 4060 Ti with 8 GB.

## Install

It takes about 5 minutes, plus the time to download models.

1. **Install ComfyUI and start it.** Leave it running.
2. **Download Comfy Studio.** Press the green **Code** button at the top of this page, then **Download ZIP**.
3. **Extract the zip. Don't skip this.** Right-click it, choose **Extract All...**, and pick a simple place like
   `C:\ComfyStudio`. Avoid Program Files.
4. **Double-click `Install Comfy Studio.bat`** in the extracted folder. If Windows says "Windows protected your PC",
   click **More info**, then **Run anyway**.
5. **Follow the installer.** It finds your ComfyUI, adds shortcuts, then offers to add the node packs and models you want.
   It asks before it adds either one.
6. **Restart ComfyUI** if it added any node packs. Close it completely, then start it again.

The installer is safe to run again at any time. It only adds what's missing, and never downloads a model you already have.

<details>
<summary><b>What the installer does, step by step</b></summary>

- Checks the folder is complete and can save files, and unblocks the downloaded files.
- Finds Python, or offers to install Python 3.12, then installs the parts Comfy Studio needs.
- Checks Windows WebView2, which the app's own window uses. Without it, the app opens in your browser.
- Finds your ComfyUI, and asks which one to use if you have several.
- Adds **Comfy Studio** to your Desktop and Start menu, starts it and checks that it opened.
- Lists the node packs your ComfyUI doesn't have yet, and asks before adding them. It uses the exact versions I tested.
  It never touches ComfyUI's graphics card libraries.
- Lists the models that suit your PC with their sizes. Type the numbers you want, or press Enter to skip.

If something fails, it stops, says what to do, and saves a report in `app\data\setup_report.txt`.

</details>

<details>
<summary><b>Install with Git instead</b></summary>

```
git clone https://github.com/AjCozie123/ComfyStudio.git
```

Open the new **ComfyStudio** folder and double-click **Install Comfy Studio.bat**.

</details>

## Your first picture

1. Start **ComfyUI**, then open **Comfy Studio** from your desktop.
2. Check the dot at the top right. Green means ComfyUI is connected.
3. Open **Workflows**. Each card says whether it suits your PC and what it still needs. Press **Set up** or **Download** on one.
4. Go back to **Create**, type what you want and press **Enter**.

**To change a photo:** press **+**, add the picture, and type the change.

![The prompt box with each button numbered and explained](docs/prompt_box.jpg)

**New to this?** Leave everything on Auto. The **Guide** page in the app explains each part, and **News** shows what changed.

### Auto or Manual

**Auto** works out your words and picks the settings for the model. **Manual** is a full screen with every step laid out from
left to right, and it sends exactly what you type.

![The Manual screen, with numbered boxes from prompt to save](docs/manual.jpg)

## Models and what they need

You only need one to start. Sizes are for a fresh install. Many files are shared, so a second workflow from the same family
is a much smaller download.

| Model | Good at | Download | Notes |
|---|---|---|---|
| **MOSS Image** | Following long, detailed descriptions | about 13 GB | Smallest to start with. New pictures only. |
| **Qwen Image 2.1** | New pictures, edits, changing the style | about 17 GB | |
| **FLUX.2 Klein 9B** | Very fast pictures and edits (4 steps) | about 18 GB | Needs a free Hugging Face account |
| **Krea 2** | Realistic pictures, outfit and costume edits, copying a style | 19 to 21 GB | |
| **Ideogram 4.6** | Words and signs in pictures, precise edits | about 21 GB | Needs a free Hugging Face account |
| **Qwen Image Edit 2509** | Edits with up to 3 pictures | about 23 GB | |
| **MiniMax H3 Character swap** | Swapping people between pictures | about 40 GB | Wants about 32 GB of RAM |
| **MiniMax H3 video** | Video with sound, long videos, scenes, editing pictures | 42 to 64 GB | Wants about 32 GB of RAM |
| **LTX 2.3** | Video from words or pictures, first and last frame | about 44 GB | Wants about 32 GB of RAM |

Downloads come from the models' Hugging Face pages and go into the right ComfyUI folder. Nothing downloads unless you press
it, and a stopped download carries on where it left off. Each model has its own licence, so check it before you use your
results commercially.

<details>
<summary><b>Models that need a Hugging Face account</b></summary>

FLUX.2 Klein 9B and Ideogram 4.6 ask you to accept their licence first.

1. Open the page the app shows you, sign in and agree to the licence.
2. Make a token at [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens). Choose the **Read** type.
3. In Comfy Studio, open **Workflows**, press **Add Hugging Face token** and paste it in.

The token stays on your PC and is only sent to Hugging Face.

</details>

<details>
<summary><b>Optional: stronger face, head and body swaps</b></summary>

Swaps work from the prompt alone: "put the woman from Picture 2 into Picture 1". Picture 1 is the photo that's kept. Only use
photos of people who are happy for you to.

For a closer likeness, put these files from [BFS Best Face Swap](https://huggingface.co/Alissonerdx/BFS-Best-Face-Swap) in
`ComfyUI/models/loras`. The app uses them by itself when it sees a swap.

| Model | Head or face | Body |
|---|---|---|
| Krea 2 Edit | `bfs_head_swap_v1.1_krea2` | `bfs_body_swap_v1_krea2` (add the head one too) |
| FLUX.2 Klein 9B | `bfs_head_v1_flux-klein_9b_step3500_rank128` | - |
| Qwen Image Edit 2509 | `bfs_head_v3_qwen_image_edit_2509` | - |
| Qwen Image 2.1 | `bfs_head_v1.1_qwen_2.1` | `bfs_body_swap_v1.0_qwen_2.1` |

</details>

## Nodes

You don't have to install these by hand. If one is missing, **Workflows** shows a banner with **Install all**. Restart ComfyUI
afterwards.

### My nodes, included with the app

| Node | What it does |
|---|---|
| **MiniMax H3 AIO** | Every MiniMax H3 video mode in one node: words, pictures or references to video, fast versions, long videos, extending a video, image editing and video inpainting. Tuned for cards with 8 to 16 GB. It builds on the MiniMax H3 packs credited below. |
| **Smart Edit for Ideogram 4.6** | Turns a short request like "change her jacket to red" into the detailed instruction Ideogram works best with. It's instant, with no extra AI model to download. |

Both also work in ComfyUI on their own. Find them in [`app/nodes`](app/nodes) and copy a folder into `ComfyUI/custom_nodes`.

I also make [**Krea2 AIO**](https://github.com/AjCozie123/Krea2-AIO), a separate node that puts a whole Krea 2 workflow in
one place. Comfy Studio doesn't need it.

### Packs by other people

Comfy Studio wouldn't work without these. Thank you to everyone who made them.

| Pack | Made by | Used for |
|---|---|---|
| [Krea 2 Edit](https://github.com/lbouaraba/comfyui-krea2edit) (included, Apache 2.0) | lbouaraba | Krea 2 edits |
| [krea2-anypaint](https://github.com/alexw5702-afk/krea2-anypaint) | alexw5702-afk | Krea 2 Paint |
| [SesquiLSR](https://github.com/LoganBooker/SesquiLSR) | LoganBooker | More detail on Krea 2 |
| [MiniMax H3 PromptBuilder](https://github.com/Adudeguyman/ComfyUI-Fantastic-MiniMaxH3-PromptBuilder) | Adudeguyman | Loading media for MiniMax H3 |
| [Spectrum for MiniMax H3](https://github.com/xmarre/ComfyUI-Spectrum-MiniMax-H3) | xmarre | Faster MiniMax H3 |
| [H3 Latent Upscaler Plus](https://github.com/xmarre/Comfyui_Minimax_h3_latent_Upscaler-Plus) | xmarre | MiniMax H3 Fast |
| [H3 Motion Context](https://github.com/Aitrepreneur/ComfyUI-H3-Motion-Context-MultiRef-V3) | Aitrepreneur | Long MiniMax H3 videos |
| [BFSNodes](https://github.com/alisson-anjos/ComfyUI-BFSNodes) | alisson-anjos | Finding people for Character swap |
| [AusBoss](https://github.com/ausboss/ComfyUI-AusBoss) | ausboss | Extending a picture |
| [MaskVidExperiments](https://github.com/drozbay/MaskVidExperiments) | drozbay | Video inpainting |
| [NKD Basic Tools](https://github.com/Nekodificador/ComfyUI-NKD-Basic-Tools) | Nekodificador | Video inpainting |
| [VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) | Kosinkadink | Video files |
| [KJNodes](https://github.com/kijai/ComfyUI-KJNodes) | kijai | Live preview, LTX 2.3 |
| [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) | city96 | Qwen Image Edit 2509 |

## Add your own workflow

Open **Workflows**, press **+ Upload workflow** and choose the `.json` file. The app looks for the prompt, pictures, size, seed,
steps and models, then gives them the same simple controls.

**It won't always work.** It depends on your ComfyUI version, which node packs you have and which model files the workflow
wants. Unusual workflows may not be read properly, and some of the app's settings may have little or no effect on them.

Use **Test run** before you add it. If a setting does nothing, try **Manual**, where you can change the workflow's own values.

## If something goes wrong

Try this first: **run `Install Comfy Studio.bat` again with ComfyUI running.** It checks everything and tells you what's wrong.

| Problem | Fix |
|---|---|
| `Can not find script file` or files are missing | You opened it from inside the zip. Use **Extract All...** first. |
| "Windows protected your PC" | **More info**, then **Run anyway**. |
| Python not found | Press **Y** when the installer offers it, or install Python 3.12 and tick **Add python.exe to PATH**. |
| The app doesn't open | Run **Start Comfy Studio.bat**. It shows the reason. |
| "ComfyUI is offline" | Start ComfyUI and wait until it's ready. |
| New nodes don't show up | Close ComfyUI completely and start it again. |
| "needs a free Hugging Face account (401)" | Accept the model's licence, then add your token on the **Workflows** page. |
| A download stopped | Press **Download** again. It carries on where it left off. |
| Out of memory | Pick a smaller size or a shorter video, close other programs, or use a lighter model. |

There's more in the **Help** folder: [Install](<Help/1 - Install.txt>), [Start and use](<Help/2 - Start and use.txt>),
[ComfyUI](<Help/3 - ComfyUI.txt>) and [Troubleshooting](<Help/4 - Troubleshooting.txt>).

## Updates

Open **Workflows** and press **Check for updates**. Your library and settings are kept, and the app goes back to the old
version by itself if an update won't start. Installed with Git? `git pull` works too.

## Your privacy

Your prompts and pictures stay on your PC. Comfy Studio runs at `http://127.0.0.1:8198`, which other devices can't reach. It
goes online to check for updates, to download the models and nodes you ask for, and to look up details about your LoRAs
(using the file's fingerprint, not the file itself).

## What's next

- Auto LoRA: adds the right LoRAs from your words.
- Inpaint on more models, not only MiniMax H3.
- Video editing: remove objects, restore and extend.
- Updates that also set up what new workflows need.

Ideas and bug reports are welcome on the [issues page](https://github.com/AjCozie123/ComfyStudio/issues). When you report a bug,
say which model you used, what you typed and which graphics card you have.
