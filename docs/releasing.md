# Make a release

1. Set `__version__` in `lapse/__init__.py`, the only place with the version: three numbers, for example `0.2.0`. Merge that into `main`.
2. Tag that commit and push the tag:

   ```
   git switch main
   git pull
   git tag v0.2.0
   git push origin v0.2.0
   ```

3. Wait for the **release** workflow on the Actions page. It runs all tests, builds the installer and makes a **draft** on the [Releases page](../../../releases). Only people who can write to the repository see a draft.
4. Check the draft. Install `Lapse-0.2.0-setup.exe` and make a short film. Rewrite the notes: the list of changes is made from the titles of the pull requests. Keep `Lapse-0.2.0-ffmpeg-source.zip`: the licence of ffmpeg asks for it.
5. Publish it. Do not mark it as a pre-release: Lapse does not tell its users about those.

**The workflow failed.** A tag that is not `v` and the version stops the build. Delete the tag, correct the version or the tag, and start again:

```
git push --delete origin v0.2.0
git tag --delete v0.2.0
```

If a draft of that version is already there, delete it first. Never move the tag of a published version: raise the version instead.
