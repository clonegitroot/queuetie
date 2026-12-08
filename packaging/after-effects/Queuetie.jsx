/* Run from File > Scripts > Run Script File in After Effects. */
(function () {
    function number(value, min, max, label) {
        if (!/^[0-9]+$/.test(value) || Number(value) < min || Number(value) > max) {
            throw new Error(label + " must be between " + min + " and " + max + ".");
        }
        return Number(value);
    }

    function send(project, port, options) {
        var query = [];
        for (var key in options) {
            if (options.hasOwnProperty(key)) {
                query.push(encodeURIComponent(key) + "=" + encodeURIComponent(options[key]));
            }
        }
        var socket = new Socket();
        socket.timeout = 20;
        project.encoding = "BINARY";
        if (!project.open("r")) {
            throw new Error("The saved project could not be opened.");
        }
        try {
            if (!socket.open("127.0.0.1:" + port, "BINARY")) {
                throw new Error("Could not connect to Queuetie. Start the After Effects pilot queue and check its port.");
            }
            var length = project.length;
            var header = "POST /jobs?" + query.join("&") + " HTTP/1.0\r\n" +
                "Host: 127.0.0.1:" + port + "\r\nContent-Type: application/octet-stream\r\n" +
                "Content-Length: " + length + "\r\nConnection: close\r\n\r\n";
            if (!socket.write(header)) {
                throw new Error("Could not send the queue request.");
            }
            var sent = 0;
            while (sent < length) {
                var chunk = project.read(Math.min(length - sent, 65536));
                if (!chunk.length || !socket.write(chunk)) {
                    throw new Error("The project upload was interrupted. Check the queue before retrying.");
                }
                sent += chunk.length;
            }
            var response = socket.read(8192);
            var status = /^HTTP\/1\.[01] (\d{3})/.exec(response);
            if (!status || status[1] !== "201") {
                var reason = /"error"\s*:\s*"([^"\\]*)"/.exec(response);
                throw new Error(reason ? reason[1] : "Could not confirm submission. Check the Queuetie dashboard before retrying.");
            }
        } finally {
            socket.close();
            project.close();
        }
    }

    var project = app.project;
    if (!project || !project.file || !/\.aep$/i.test(project.file.name)) {
        alert("Save this project as an .aep file before sending it to Queuetie.", "Queuetie");
        return;
    }
    var renderQueue = project.renderQueue;
    if (!renderQueue.numItems || renderQueue.rendering) {
        alert("Add a composition to the After Effects Render Queue and stop any local render first.", "Queuetie");
        return;
    }
    var version = /^(\d+)\.(\d+)(?:\.(\d+))?/.exec(app.version);
    if (!version) {
        alert("Queuetie could not identify this After Effects version.", "Queuetie");
        return;
    }

    var dialog = new Window("dialog", "Queue After Effects render");
    dialog.alignChildren = ["fill", "top"];
    dialog.add("statictext", undefined, "Choose a saved PNG sequence from the After Effects Render Queue.");
    var settings = dialog.add("panel", undefined, "Render settings");
    settings.alignChildren = ["fill", "top"];
    function row(inGroup, title) {
        var group = inGroup.add("group");
        var label = group.add("statictext", undefined, title);
        label.preferredSize.width = 125;
        return group;
    }
    function field(inGroup, title, value, characters) {
        var input = row(inGroup, title).add("edittext", undefined, value);
        input.characters = characters;
        return input;
    }

    var items = row(settings, "Render queue item").add("dropdownlist");
    items.preferredSize.width = 260;
    for (var i = 1; i <= renderQueue.numItems; i++) {
        items.add("item", i + ". " + renderQueue.item(i).comp.name);
    }
    items.selection = 0;
    var name = field(settings, "Job name", "", 30);
    var first = field(settings, "First frame", "", 10);
    var last = field(settings, "Last frame", "", 10);
    var step = field(settings, "Frame step", "1", 10);
    var priority = row(settings, "Queue priority").add("dropdownlist", undefined, ["Low", "Normal", "High"]);
    priority.selection = 1;
    var batch = field(settings, "Frames per task", "", 10);
    batch.helpTip = "Leave blank for the queue default. Use 0 for one task.";
    settings.add("statictext", undefined, "Task size: blank uses the queue default. 0 puts all frames in one task.");

    function selectItem() {
        var item = renderQueue.item(items.selection.index + 1);
        var comp = item.comp;
        var startFrame = comp.displayStartFrame + Math.round(item.timeSpanStart / comp.frameDuration);
        name.text = comp.name;
        first.text = String(Math.max(0, startFrame));
        last.text = String(Math.max(0, startFrame + Math.round(item.timeSpanDuration / comp.frameDuration) - 1));
    }
    items.onChange = selectItem;
    selectItem();

    var delivery = dialog.add("panel", undefined, "Queue and delivery");
    delivery.alignChildren = ["fill", "top"];
    var port = field(delivery, "Local queue port", "8775", 10);
    var destination = row(delivery, "Output folder");
    var output = destination.add("edittext");
    output.characters = 24;
    destination.add("button", undefined, "Choose…").onClick = function () {
        var folder = Folder.selectDialog("Choose where Queuetie delivers the PNG frames");
        if (folder) {
            output.text = folder.fsName;
        }
    };
    delivery.add("statictext", undefined, "Leave the folder blank to keep outputs in the Queuetie queue.");
    var confirm = dialog.add("checkbox", undefined, "This item has one PNG output and renders independently without linked assets.");
    var status = dialog.add("statictext", undefined, "", {multiline: true});
    status.preferredSize = [475, 35];
    var buttons = dialog.add("group");
    buttons.alignment = "right";
    buttons.add("button", undefined, "Cancel", {name: "cancel"});
    var submit = buttons.add("button", undefined, "Save and Add to Queue", {name: "ok"});
    submit.onClick = function () {
        submit.enabled = false;
        try {
            var item = renderQueue.item(items.selection.index + 1);
            if (!confirm.value || item.numOutputModules !== 1) {
                throw new Error("Confirm the pilot requirements and use exactly one PNG output module.");
            }
            var job = name.text.replace(/^\s+|\s+$/g, "");
            if (!job || job.length > 160) {
                throw new Error("Enter a job name up to 160 characters.");
            }
            var start = number(first.text, 0, 999999, "First frame");
            var end = number(last.text, start, Math.min(999999, start + 9999), "Last frame");
            var frameStep = number(step.text, 1, 999999, "Frame step");
            var queuePort = number(port.text, 1, 65535, "Local queue port");
            var options = {
                name: job, start: start, end: end, step: frameStep, priority: priority.selection.index - 1,
                renderer: "after-effects", renderer_version: version[1] + "." + version[2] + "." + (version[3] || "0"),
                output_format: "PNG", queue_item: items.selection.index + 1, confirm_pilot_project: "1",
                native_project: "1"
            };
            if (batch.text !== "") {
                options.batch_size = number(batch.text, 0, 10000, "Frames per task");
            }
            if (output.text) {
                var folderPath = new Folder(output.text).fsName;
                var tail = folderPath.charAt(folderPath.length - 1);
                options.output = tail === "/" || tail === "\\" ? folderPath : folderPath + "/";
            }
            status.text = "Saving and sending the project…";
            dialog.update();
            project.save();
            send(project.file, queuePort, options);
            dialog.close(1);
        } catch (error) {
            status.text = error.message || String(error);
            submit.enabled = true;
        }
    };
    if (dialog.show() === 1) {
        alert("Render added to the Queuetie queue.", "Queuetie");
    }
}());
