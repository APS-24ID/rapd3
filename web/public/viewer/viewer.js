// Shows a model in its maps in this frame. The page around it posts
//   { model: ArrayBuffer, name, maps: ArrayBuffer (MTZ), sites: [{ label, at: [x, y, z] }] }
// once this one has posted { ready: true }, and is told { shown: true } or { problem }.
'use strict';

const $ = (id) => document.getElementById(id);
const tell = (what) => parent.postMessage(what, location.origin);
const LABELS = ['FWT', 'PHWT', 'DELFWT', 'PHDELWT'];
const LEVELS = [1.5, 3.5]; // rmsd, as people contour them in Coot
const RADIUS = 11; // Å
const HALF_HEIGHT = 11; // Å from the middle of the view to its top

// GemmiMol can also edit a model. Nothing here is saved, so its menus are not made.
GM.Viewer.prototype.create_metals_menu = () => {};

let started = false;
addEventListener('message', (event) => {
  if (event.source !== parent || event.origin !== location.origin || started) return;
  started = true;
  show(event.data).then(
    () => tell({ shown: true }),
    (error) => {
      $('hud').textContent = '';
      tell({ problem: String((error && error.message) || error) });
    },
  );
});
tell({ ready: true });

async function show({ model, name, maps, sites }) {
  const gemmi = await Gemmi({ locateFile: (file) => file });
  const v = new GM.Viewer({
    viewer: 'viewer', hud: 'hud', help: 'none', viewer_mode: 'viewer',
    map_radius: RADIUS, max_map_radius: 25, gemmi,
  });
  if (!v.renderer) throw new Error('this browser cannot draw in 3D (it has no WebGL)');
  // Never ask others about a ligand: see index.html.
  v.fetch_monomer_cifs = async () => [];
  v.fetch_link_library = async () => null;

  await v.load_structure_from_buffer(gemmi, model, name);
  GM.load_maps_from_mtz_buffer(gemmi, v, gemmi.readMtz(maps), LABELS);
  if (v.map_bags.length < 2) throw new Error('its maps could not be calculated');

  v.camera.zoom = v.camera.top / HALF_HEIGHT;
  v.controls.slab_width = [4, 6, null];
  v.update_camera();

  const level = (n, to) => {
    v.map_bags[n].isolevel = to;
    v.redraw_map(v.map_bags[n]);
    v.request_render();
  };
  const said = [
    slider('full', LEVELS[0], (to) => level(0, to), ' σ'),
    slider('difference', LEVELS[1], (to) => level(1, to), ' σ'),
  ];
  // Scrolling and the + and − keys change the levels too, as in Coot.
  const change = v.change_isolevel_by.bind(v);
  v.change_isolevel_by = (n, by) => {
    change(n, by);
    said[n](v.map_bags[n].isolevel);
    $('hud').textContent = '';
  };
  slider('radius', RADIUS, (to) => {
    v.config.map_radius = to;
    v.redraw_maps(true);
    v.request_render();
  }, ' Å');

  // The density of neighbouring molecules looks unexplained without them.
  // They are found about the middle of the view, so again at each site.
  const copies = () => {
    if (v.sym_model_bags.length) v.toggle_symmetry();
    if ($('copies').checked) v.toggle_symmetry();
    $('hud').textContent = '';
  };
  const go = (at) => {
    v.recenter(at, undefined, 1);
    copies();
  };
  $('copies').addEventListener('change', copies);

  const buttons = sites.map(({ label, at }) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = label;
    b.addEventListener('click', () => {
      buttons.forEach((other) => other.setAttribute('aria-pressed', String(other === b)));
      go(at);
    });
    $('sites').append(b);
    return b;
  });
  $('bar').hidden = false;
  v.resize();
  if (buttons.length) {
    buttons[0].setAttribute('aria-pressed', 'true');
    go(sites[0].at);
  } else {
    go();
  }
  $('hud').textContent = '';
}

function slider(id, value, change, unit) {
  const input = $(id);
  const said = input.nextElementSibling;
  const say = () => (said.textContent = input.value + unit);
  input.value = value;
  input.addEventListener('input', () => {
    say();
    change(Number(input.value));
  });
  say();
  change(value);
  return (to) => {
    input.value = to;
    said.textContent = Number(to).toFixed(1) + unit;
  };
}

$('bar').addEventListener('submit', (event) => event.preventDefault());
