from setuptools import setup

APP = ['textcounter.py']
DATA_FILES = []
OPTIONS = {
    'argv_emulation': False,
    'packages': ['rumps', 'AppKit', 'ApplicationServices'],
    'includes': ['Foundation', 'subprocess'],
    'plist': {
        'CFBundleName': 'TextCounter',
        'CFBundleDisplayName': 'TextCounter',
        'CFBundleIdentifier': 'com.ludwigfun.textcounter',
        'LSUIElement': True,  # Run as agent (no dock icon, only menubar)
        'NSHighResolutionCapable': True,
        # Shown in the macOS Accessibility prompt / System Settings row.
        'NSAccessibilityUsageDescription':
            'TextCounter reads the currently-selected text in the frontmost '
            'window so it can show live word and character counts in the menubar.',
    },
}

setup(
    app=APP,
    data_files=DATA_FILES,
    options={'py2app': OPTIONS},
    setup_requires=['py2app'],
)
