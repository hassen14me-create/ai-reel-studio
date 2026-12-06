Read the project brief fully, then work on Stage 1 only (the render service). Don't start Stage 2.

1. Explore first, without changing anything:
   - Look through `reference-reel/` and play `reference-output/shoe-reel-v2.mp4` frame by frame (ffmpeg) to understand the look.
   - SSH into my VPS, read-only. Check:
     - OS and Docker/Compose versions
     - `docker network ls`
     - `/opt/n8n/docker-compose.yml` (never print secrets or env values)
     - free RAM and disk
     - whether swap exists

2. Write a short plan and wait for my OK before writing code. The plan should cover:
   - the template's variables and how today's cuts map onto shotA / shotB / shotC
   - the clip-prep script
   - the render service design (API, queue, container)
   - how it joins the n8n network without touching /opt/n8n
   - how you'll run the done-tests

3. After I approve: build and test locally first if this machine can render, then deploy to the VPS. Ask me before every command that changes something on the VPS.

4. Finish with the Stage 1 done-tests from the project brief. Report:
   - what you built
   - the test results, with timings and peak RAM
   - anything that differed from the project brief
