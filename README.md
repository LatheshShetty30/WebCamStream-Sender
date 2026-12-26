# WebCam Stream Sender

Send your PC's webcam to a VR headset over your local network with WebRTC. This app is the **sender**. It is written in Python and needs no Unity.

The **viewer** that runs on PCVR or Quest is a Unity project: [WebCamFeed_WebRTC](https://github.com/LatheshShetty30/WebCamFeed_WebRTC). You need to build it once to use this sender.

<img src="docs/app.png" alt="The sender app streaming a test pattern" width="520">

## Requirements

- Windows with [Python](https://www.python.org/downloads/) (tested with 3.15.3), with Python added to PATH
- A viewer built from [WebCamFeed_WebRTC](https://github.com/LatheshShetty30/WebCamFeed_WebRTC)
- PC and headset on the same local network

## Setup

1. Download or clone this repo:
   ```sh
   git clone https://github.com/LatheshShetty30/WebCamStream-Sender.git
   ```
2. Double-click **`run_sender.bat`**. The first run creates a `.venv` folder and downloads the dependencies.
3. Press **Browse** and choose your viewer project's `Assets/WebcamStream/Resources/WebcamStreamSettings.asset`. It holds the pairing key. To skip this step next time, copy the file next to `app.py`.
4. Choose a **Camera**. Pick **Test pattern** to check the connection without one.
5. Press **Start**, and allow the app through Windows Firewall on **Private** networks.
6. Start the viewer.

From a terminal instead:

```sh
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Without a window: `python sender.py --settings <file> --camera "Camera name"`, or `--test-pattern`.

## Set up the viewer scene for this sender

The viewer is built in Unity from [WebCamFeed_WebRTC](https://github.com/LatheshShetty30/WebCamFeed_WebRTC). Do this once. You do **not** build the Unity sender.

1. Install Unity 6000.3, adding **Android Build Support** (with SDK, NDK and OpenJDK) if you use Quest standalone.
2. Clone the viewer project and open it in Unity Hub:
   ```sh
   git clone https://github.com/LatheshShetty30/WebCamFeed_WebRTC.git
   ```
3. Open **Tools > WebCam Stream**. This creates the settings file with your pairing key.
4. Leave the camera settings alone; you choose the camera in this app. Keep ports 47800 and 47801, and leave **Sender Address** empty.
5. Leave **Viewer Scene** empty to use the default screen.
6. Press **Build PCVR Viewer** or **Build Quest APK**. The result is in the project's `Builds` folder.
7. In this app, press **Browse** and choose `Assets/WebcamStream/Resources/WebcamStreamSettings.asset` from that project.
8. Press **Start** here, then start the viewer.

The viewer project's README covers installing on the headset, firewall settings and custom scenes.

## Do's and don'ts

| Do | Don't |
|---|---|
| Use the settings file of the project that built your viewer | Don't commit or share that file. Anyone with the key can watch your camera on your network |
| Close other apps that use the camera or ports 47800 and 47801 | Don't run this and the Unity sender at the same time |
| Keep your Windows network set to **Private** | Don't expose those ports to the internet |
| Tell people when a camera is streaming them | Don't use it to watch anyone without their consent |

## Troubleshooting

- **Viewer stays on "Looking for the sender..."**: check the firewall, that both devices are on the same network, and that your router has no client isolation.
- **Viewer connects and drops at once**: the settings file does not match the viewer build.
- **Camera fails to open**: close other apps using it, and allow desktop apps to use the camera in Windows privacy settings.
- **Low frame rate**: try better lighting.

## Status

Early. Tested on one Windows PC against the Unity PCVR viewer: webcam, test pattern, switching between them, stop and start. The webcam ran at about 15 fps at 1280x720; the reason is not confirmed.

Not tested: the Quest viewer, a second computer, Linux, or unplugging the camera while streaming. Video only, no audio.

## License

[MIT](LICENSE). Dependencies ([aiortc](https://github.com/aiortc/aiortc), [PyAV](https://github.com/PyAV-Org/PyAV), [pygrabber](https://github.com/andreaschiavinato/python_grabber)) have their own licenses.
