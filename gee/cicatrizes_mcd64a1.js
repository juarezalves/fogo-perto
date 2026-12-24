// Cicatrizes de queimada do MODIS MCD64A1 (NASA, 500 m, mensal, com o dia da queima),
// exportadas em GeoJSON para a avaliação do fogo-perto (`fogo-perto avaliar-historico`).
//
// Como usar: abra code.earthengine.google.com (precisa de conta no Google Earth Engine,
// gratuita para uso não comercial), cole este script, ajuste a área e o período e clique em
// Run. Depois, na aba Tasks, rode a exportação: o arquivo vai para o seu Google Drive.
//
// Catálogo: https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MCD64A1
// Citação: Giglio, L. et al. MCD64A1 MODIS/Terra+Aqua Burned Area Monthly L3 Global 500m
// SIN Grid V061. NASA LP DAAC. doi:10.5067/MODIS/MCD64A1.061

var inicio = '2024-06-01';
var fim = '2024-12-01';                                       // exclusivo
var area = ee.Geometry.Rectangle([-59.0, -10.0, -46.0, 2.7]); // Pará, com folga

var meses = ee.ImageCollection('MODIS/061/MCD64A1')
  .filterDate(inicio, fim)
  .select('BurnDate');

var cicatrizes = ee.FeatureCollection(meses.map(function (img) {
  var ano = ee.Number.parse(img.date().format('YYYY'));
  var queimado = img.updateMask(img.gt(0)).toInt();
  // Um polígono por grupo de pixels vizinhos que queimaram no mesmo dia do ano.
  var vetores = queimado.reduceToVectors({
    geometry: area,
    scale: 463.3127,
    geometryType: 'polygon',
    labelProperty: 'dia_do_ano',
    maxPixels: 1e10,
    bestEffort: true
  });
  return vetores.map(function (f) {
    var dia = ee.Date.fromYMD(ano, 1, 1).advance(ee.Number(f.get('dia_do_ano')).subtract(1), 'day');
    return ee.Feature(f.geometry(), {
      dia: dia.format('YYYY-MM-dd'),
      mes: dia.format('YYYY-MM'),
      fonte: 'MCD64A1.061'
    });
  });
})).flatten();

print('Cicatrizes (amostra)', cicatrizes.limit(5));
Map.centerObject(area, 6);
Map.addLayer(meses.max(), {min: 1, max: 366, palette: ['yellow', 'red']}, 'Dia da queima');

Export.table.toDrive({
  collection: cicatrizes,
  description: 'cicatrizes_mcd64a1_para_2024',
  fileFormat: 'GeoJSON'
});
