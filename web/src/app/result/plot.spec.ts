import { bytes, shortHash, withSu } from '../format';
import { H, W, draw, nearest, tickLabel } from './plot';

const LEFT = 54;
const RIGHT = W - 12;

describe('a plot block’s figure', () => {
  it('draws a reversed axis from its data, as mxi’s CC½ plot asks', () => {
    const d = draw({
      data: [{ type: 'scatter', mode: 'lines+markers', name: 'CC½', x: [4, 2, 1.5], y: [0.99, 0.9, 0.4] }],
      layout: { xaxis: { autorange: 'reversed', title: { text: 'Resolution (Å)' } }, yaxis: { range: [0, 1] } },
    });
    const [s] = d.series;
    expect(s.markers.length).toBe(3);
    // reversed: the lowest resolution (largest d) is on the left
    expect(s.markers[0].x).toBeLessThan(s.markers[2].x);
    expect(s.markers[0].x).toBeGreaterThanOrEqual(LEFT);
    expect(s.markers[2].x).toBeLessThanOrEqual(RIGHT);
    expect(s.line.length).toBe(1);
    expect(d.y.ticks.map((t) => t.label)).toEqual(['0', '0.2', '0.4', '0.6', '0.8', '1']);
    expect(d.label).toBe('CC½ by Resolution (Å)');
    expect(s.points[0]).toMatchObject({ at: 'Resolution (Å) 4', value: '0.99' });
  });

  it('takes a log axis’s range in powers of ten, and its own tick labels', () => {
    const d = draw({
      data: [{ x: [0.1, 0.2, 0.3], y: [50, 5, 0.5] }],
      layout: {
        xaxis: { tickvals: [0.1, 0.3], ticktext: ['3.16', '1.83'] },
        yaxis: { type: 'log', range: [-1, 2] },
      },
    });
    expect(d.x.ticks.map((t) => t.label)).toEqual(['3.16', '1.83']);
    expect(d.y.ticks.map((t) => t.label)).toContain('10');
    const ys = d.series[0].markers.map((m) => m.y);
    expect(ys[0]).toBeLessThan(ys[1]);
    expect(ys[2]).toBeLessThan(H);
  });

  it('draws a threshold across the plot, breaks a line at a missing value, and names what it cannot draw', () => {
    const d = draw({
      data: [
        { x: [1, 2, 3, 4], y: [1, null, 3, 4], mode: 'lines' },
        { type: 'heatmap', z: [[1]] },
      ],
      layout: { shapes: [{ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: 2, y1: 2, label: { text: 'limit' } }] },
    });
    expect(d.series.length).toBe(1);
    expect(d.series[0].markers).toEqual([]);
    expect(d.series[0].line.length).toBe(1); // the lone first point makes no line
    expect(d.rules[0]).toMatchObject({ x1: LEFT, x2: RIGHT, label: 'limit' });
    expect(d.undrawn[0]).toContain('“heatmap”');
  });

  it('says places on a 1/d² axis in Å, or as the figure says them', () => {
    const at = [4, 2, 1.5].map((d) => 1 / d ** 2);
    const layout = { xaxis: { title: { text: 'Resolution (Å)' }, tickvals: at, ticktext: ['4', '2', '1.5'] } };
    const [plain, own] = draw({
      data: [
        { x: at, y: [1, 2, 3] },
        { x: at, y: [1, 2, 3], customdata: ['9–4 Å', '4–2 Å', '2–1.5 Å'], hovertext: ['a\nb', '', ''] },
      ],
      layout,
    }).series;
    expect(plain.points.map((p) => p.at)).toEqual(['4.00 Å', '2.00 Å', '1.50 Å']);
    expect(own.points[0]).toMatchObject({ at: '9–4 Å', more: ['a', 'b'] });
  });

  it('says every trace’s nearest value where it is pointed at', () => {
    const { series } = draw({ data: [{ name: 'a', x: [0, 1, 2], y: [1, 2, 3] }, { name: 'b', x: [0, 2], y: [1234.5, 6] }] });
    const said = nearest(series, series[0].points[0].x + 5, W);
    expect(said?.values.map((v) => `${v.name} ${v.value}`)).toEqual(['a 1', 'b 1,235']);
    expect(said?.leftSide).toBe(false);
    expect(nearest(series, W, W)?.leftSide).toBe(true);
    expect(nearest([], 5, W)).toBeNull();
  });

  it('colours its traces in one order, and leaves out labels that would run together', () => {
    const d = draw({ data: Array.from({ length: 4 }, () => ({ x: [1, 2], y: [1, 2] })) });
    expect(d.series.map((s) => s.colour)).toEqual(['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--run)']);
    const close = { data: [{ x: [0, 100], y: [0, 1] }], layout: { xaxis: { tickvals: [0, 98, 100], ticktext: ['0', '1.55', '1.51'] } } };
    expect(draw(close).x.ticks.map((t) => t.label)).toEqual(['0', '1.51']);
  });

  it('labels ticks with no more digits than they need', () => {
    expect([0, 0.25, 1.5, 100, 0.0004].map(tickLabel)).toEqual(['0', '0.25', '1.5', '100', '4e-4']);
  });
});

describe('figures as the result page writes them', () => {
  it('gives a value with its uncertainty in the last digits', () => {
    expect(withSu(57.74152527, 0.00013)).toBe('57.7415(1)');
    expect(withSu(149.96092, 0.000548)).toBe('149.9609(5)');
    expect(withSu(78.0614, 0.0096)).toBe('78.06(1)');
    expect(withSu(90, 0)).toBe('90');
    expect(withSu(90.123, null)).toBe('90.12');
  });

  it('gives sizes and hashes short', () => {
    expect(bytes(21885)).toBe('21 KB');
    expect(bytes(3023200)).toBe('2.9 MB');
    expect(bytes(500)).toBe('500 B');
    expect(shortHash('3cccbc5177c866e7de5283ebced600fd3d20852f450c898a85f9d7a72ce169b8')).toBe('3cccbc…69b8');
  });

  it('puts no mark between two whole numbers, such as cycles', () => {
    const cycles = Array.from({ length: 13 }, (_, n) => n);
    const marks = (x: number[]) => draw({ data: [{ type: 'scatter', x, y: x.map(() => 1) }] }).x.ticks.map((t) => t.label);
    expect(marks(cycles).every((t) => Number.isInteger(Number(t)))).toBe(true);
    expect(marks([0, 1, 2])).toEqual(['0', '1', '2']);
  });
});
