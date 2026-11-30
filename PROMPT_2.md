Follow AGENTS.md.

You are to develop a small containerized web app. This web app is intended to visualize data related to GaN LEDs, allowing for easy extraction and visualization of various components of the LED. It will be used by semiconductor researchers attempting to develop high-frequency, low-power LEDs for optical communication. The primary focus is on visualization for use in presentations and data extraction for the LEDs from measurements.

First, for easy cohesive visualization, the topmost section of the web app is intended to be an LED material stack visualization tool. The user can select the LED substrate material, LED buffer layer, number of quantum wells, quantum well compositions, electron blocking layer composition if relevant, and the thicknesses of all associated layers. Beside these inputs is a visualization showing the material stack, with the substrate on bottom and all other layers added on top, with thicknesses labeled beside the material stack. The diagram does not need to be to scale, but rather serves as a quick tool to describe the LED material structure without needing to painstakingly align rectangles manually in a PowerPoint presentation. Textboxes should allow users to title each layer as desired, and add new layers as they see fit, each with thicknesses, and arrow buttons should allow them to change the relative positioning of each layer.

This is a Dockerized, containerized project. Inside of the folder provided for you in this project, you will find docker-demo-example, which contains an extremely basic but functional web app. Follow its general Dockerization procedure.

## Rules
- Run code and tests through `make`, not directly on the laptop.
- Keep changes small; update/add a test for each change.
- Do not edit the Dockerfile unless asked.