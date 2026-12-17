# Original media staging

The original ZIP is split into 37 binary parts solely for transport. From this directory:

```sh
cat staging/source-*.bin > Chinese_Trip_Hop_Original_Source_Package.zip
printf '%s  %s\n' '4f3327871eb2fadcf050e788b480551985f7171a9e7fb5bb7444492aab5ddd2d' Chinese_Trip_Hop_Original_Source_Package.zip | sha256sum -c -
```

After checksum verification, extract and validate original files against SOURCE_INVENTORY.json. No Google Drive credentials are needed. Standard GitHub Release publication can follow from the runner; this branch contains the actual source bytes already.
