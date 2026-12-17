# Original source transport

37 ordered binary chunks, 90,056,531 bytes. Original ZIP SHA-256: `4f3327871eb2fadcf050e788b480551985f7171a9e7fb5bb7444492aab5ddd2d`.

From this directory:

```sh
cat source-*.bin > /tmp/Chinese_Trip_Hop_Original_Source_Package.zip
printf '%s  %s\n' 4f3327871eb2fadcf050e788b480551985f7171a9e7fb5bb7444492aab5ddd2d /tmp/Chinese_Trip_Hop_Original_Source_Package.zip | sha256sum -c -
unzip -t /tmp/Chinese_Trip_Hop_Original_Source_Package.zip
```

Contains the original 33 artwork files, original MP3, and source inventory. Owner authorized publication 2026-12-16. No creative acceptance implied.
