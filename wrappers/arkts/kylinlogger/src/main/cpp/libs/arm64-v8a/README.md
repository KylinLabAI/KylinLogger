# Place the OHOS core slice here (or point KYLINLOGGER_OHOS_LIB at it).

`libkylinlogger.so` for `arm64-v8a` is produced by the repo build entry point:

```
python scripts/build.py --config release build --lang rust --platform ohos-arm64 --allow-cross
```

The staged file is `build/ohos-arm64/release/lib/libkylinlogger.so`. Copy it here
before a standalone `hvigorw assembleHar`, or keep it outside the tree and export
`KYLINLOGGER_OHOS_LIB` (which CMake prefers). The binary is a build input and is
git-ignored -- release binaries belong to release assets, never the repository.
