# 3D plant page: source of the bundled script

`plant3d.js` draws the plant in the browser with [three.js](https://threejs.org)
(MIT licence). `geothermal_potential.plant3d` writes the page: the plant data as
JSON plus the bundled script `src/geothermal_potential/web/plant3d.bundle.js`, so
the page works offline and needs nothing but a browser. The bundle is committed,
so Python users never need Node.

To change the page, edit `plant3d.js` and rebuild the bundle (Node 18 or later):

```
cd web
npm install
npm run build
```

Then run `pytest` and open a page written by `examples/run_plant_3d.py`.
