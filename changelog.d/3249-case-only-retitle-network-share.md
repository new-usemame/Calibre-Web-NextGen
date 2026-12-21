### Fixed

- **Changing only the capitals of a title no longer deletes the book on some network shares.** On a library stored on a share that gives each spelling of a file name its own file number (for example a Windows or NAS share mounted over SMB/CIFS), renaming "WHITE AS SNOW" to "White as Snow" took the book file for a duplicate of itself and removed it. The folder and file are now renamed in place, and a rename never deletes an identical file before moving the book over it. (#3249)
