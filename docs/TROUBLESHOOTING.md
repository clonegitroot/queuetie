# Troubleshooting

## Blender cannot submit a job

Start the manager and open `http://127.0.0.1:8765`. Check the manager URL in the extension preferences, enable **Allow Online Access**, and save the scene. The extension supports one active scene and PNG or single-layer OpenEXR output. A shared studio gateway requires its configured HTTPS URL and an artist credential.

## A worker stays offline

Keep the launcher window open, verify the manager's private network address and port, and check the firewall between the two machines. Copy a new **Pair worker** link if access was revoked or an unused strict-pairing link expired. Make sure both sides use the same renderer module and a matching Blender version. Workers in a different pool or in Drain mode cannot claim incompatible work.

## A scene works locally but reports missing assets

Open **Settings → Shared asset folders → Browse folders** and choose the mount. **Check this folder** verifies access on the computer running this dashboard. Mount the same share on each worker in the account that runs queuetie. Compare the configured roots with the paths shown in the job’s render log. For Windows mapped drives, check that the launcher can see the drive letter. Use a UNC path if the mapping is session-specific. Resubmit after changing mappings or updating the extension because jobs capture their mappings at submission. Blender’s bundled libraries resolve against each worker’s Blender installation. Test third-party add-on dependencies and simulations with **Test Frames**.

If you can accept a render with missing content, choose **Shared paths** and enable **Ignore missing linked assets** in Blender’s submission dialog. queuetie lists unavailable links in the local render log or worker console. Review **Test Frames** to see how Blender renders the scene with the available inputs.

## Frames are missing from the delivery folder

Check the job’s saved output path and render log. Test frames stay in the dashboard. Production PNG or OpenEXR frames go to the configured path on the manager. If the submission originated on another OS, its output directory needs a shared-root mapping unless the studio manager overrides the output root. Rendered frames only count as delivered after the manager accepts them.

## Restarting or updating shows an empty queue

Verify that the new manager uses the same queue folder. Use **Choose Queue Folder** on macOS while the manager is stopped or set `QUEUETIE_DATA` for portable launches. Back up the entire queue folder while the manager is stopped before moving or upgrading it. Keep published output paths accessible after the move.

## Check for updates cannot see a release

The checker reads stable releases. Validation previews are listed on GitHub Releases. Private downloads require repository access. Use an existing GitHub CLI login, a read-only token supplied through `QUEUETIE_UPDATE_TOKEN`, or open GitHub Releases in a signed-in browser.


## Windows renders on the CPU

Auto mode asks Blender which GPU backends are available on the Windows
machine. In the Workers tab or manager log, look for OptiX or CUDA on NVIDIA,
HIP on AMD, or oneAPI on Intel. Open **Job details → Tasks** to check the latest Cycles selection. A verified result identifies the path tracer. CPU activity during setup or denoising alone does not establish CPU sampling. Update all Blender workers. Explicit CPU scenes and temporary CPU overrides use CPU sampling. If the log reports no compatible GPU, check
that Blender detects the card in **Preferences → System → Cycles Render
Devices** on that computer. To select a
specific GPU backend, set `QUEUETIE_CYCLES_DEVICE` before starting queuetie.
