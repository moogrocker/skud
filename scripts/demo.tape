# Recorded by scripts/record_demo.sh (made-up library, no network).
Output docs/images/demo.gif

Set Shell "bash"
Set FontSize 15
Set Width 1500
Set Height 720
Set Padding 16
Set Theme "Catppuccin Mocha"
Set TypingSpeed 80ms

Hide
Type "source $DEMO_ENV && cd /tmp && clear"
Enter
Show

Type "skud"
Sleep 600ms
Enter
Sleep 2500ms

# pick a playlist, move to its tracks
Down
Sleep 1200ms
Right
Sleep 800ms
Down@500ms 3
Sleep 600ms

# select two tracks
Space
Down
Sleep 400ms
Space
Sleep 1500ms
Space
Up
Space
Sleep 600ms

# only the NEW ones, then back
Type "f"
Sleep 2000ms
Type "f"
Sleep 1200ms

# the Rekordbox menu, then the uncertain matches
Type "r"
Sleep 2000ms
Down
Sleep 800ms
Enter
Sleep 2500ms
Type "m"
Sleep 1800ms
Escape
Sleep 1000ms

# the keys
Type "?"
Sleep 3000ms
Escape
Sleep 800ms

Type "q"
Sleep 800ms
