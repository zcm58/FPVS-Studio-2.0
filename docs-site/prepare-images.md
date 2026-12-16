# Prepare Stimuli

FPVS Studio can run image conditions and word conditions. Prepare your stimuli
before you build the project so setup is easier.

## Image Folder Layout

For image conditions, keep each stimulus group in its own folder.

Each condition usually has:

- one folder for base images
- one folder for oddball images

For example:

```text
Faces_Base\
Faces_Oddball\
Objects_Base\
Objects_Oddball\
```

This makes it easier to select the correct folders in the Conditions step.

## Image File Rules

FPVS Studio supports `.png`, `.jpg`, and `.jpeg` source images.

For the cleanest setup:

- use square images
- keep images within the same folder at the same size
- use PNG when possible
- use clear file names

The source image size does not have to match the on-screen display size. The
on-screen size is set in **Image Size**. To check fixation visibility, select
**Response and Appearance**. Use **Custom…** under **Default color** or **Change
color** to choose a color or enter its hex value, then compare the two crosses
against the experiment background.

## Fix Image Folders During Setup

FPVS Studio checks image folders when you leave the Conditions step. If a folder
has mixed sizes, non-square images, or mixed file types, the app can create clean
project-local PNG copies for you.

The normal choices are:

- `512x512`
- `256x256`

Use the cleaned copies for the project instead of editing the original files by
hand.

## Image Resizer Tool

You can also prepare a folder before project setup with the built-in Image
Resizer.

Open it from:

```text
Tools > Image Resizer
```

Use **Output size (px)** to select a square preset (512 by default, 256 or
1024) or **Custom** to enter width and height from 1 to 8192 pixels. Studio
center-crops the image to fit. Check the edges of your stimuli after resizing.

**Resize Images** creates the output folder shown beside the source folder.
For a custom size, the folder name includes the dimensions. If you choose your
own folder, Studio keeps it when you switch sizes and skips existing files.

The Image Resizer does not change any open project. After it finishes, select the
new output folder when you set up a condition.

## Additional Image Conditions

Use Add or Duplicate in Conditions to create another condition, then choose its
base/oddball folders and edit its settings normally. If you prepare grayscale,
rotated or phase-scrambled images separately, keep each resulting stimulus group
in its own folder and import it like other image stimuli.

Existing saved conditions retain their image variants and presentation transforms.

## Word Stimuli

For word conditions, type or paste one word or short phrase per line in the
Conditions step. You do not need image folders for word conditions.
