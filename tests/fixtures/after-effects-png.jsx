(function () {
    if (app.project.file || app.project.numItems || app.project.renderQueue.numItems) {
        alert("The Queuetie fixture requires an empty project.");
        return;
    }
    var comp = app.project.items.addComp("Queuetie PNG Fixture", 160, 96, 1, 1, 10);
    comp.layers.addSolid([0.06, 0.1, 0.2], "Background", 160, 96, 1);
    var layer = comp.layers.addSolid([0.8, 0.25, 0.1], "Moving patch", 32, 32, 1);
    var position = layer.property("ADBE Transform Group").property("ADBE Position");
    position.setValueAtTime(0, [32,48]);
    position.setValueAtTime(0.5, [120,48]);
    var item = app.project.renderQueue.items.add(comp);
    item.outputModule(1).applyTemplate("PNG Alpha");
    item.outputModule(1).file = new File(Folder.temp.fsName + "/queuetie-preview_[######].png");
}());
