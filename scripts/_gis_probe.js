/* 注入 gis-map.html 的断言脚本（由 scripts/_gis_live_smoke_mock.py 提供）。
   目标：用数值证明"声波误差圈半径"与"热力图中心/半径/权重"两点已对齐 web。
   结果全部走 console.log —— CDP 工具会把浏览器 console 原样打印出来。 */
(function () {
  window.onerror = function (msg, url, line) { console.log('TEST ERROR ' + msg + ' @line ' + line); };
  window.addEventListener('unhandledrejection', function (e) {
    console.log('TEST REJECT ' + ((e.reason && e.reason.message) || e.reason));
  });

  function f(v, n) { return (v == null || isNaN(v)) ? String(v) : Number(v).toFixed(n == null ? 3 : n); }

  setTimeout(function () {
    try {
      var st = document.getElementById('cfgTxt');
      console.log('TEST status=' + (st ? st.textContent : 'MISSING'));
      console.log('TEST threshold=' + HEAT_THRESHOLD + ' ratio=' + HEAT_RADIUS_RATIO
        + ' rings=' + HEAT_RINGS.length);

      // 1) 权重：与 web resolveHeatWeights 同口径（阈值 10%、健康线 6%）
      var rates = BAL.map(function (b) { return [b.zoneId, b.balanceRate]; });
      console.log('TEST rates=' + JSON.stringify(rates));
      rates.forEach(function (r) {
        console.log('TEST heatWeight zone' + r[0] + ' rate=' + r[1] + ' -> ' + f(heatWeight(r[1]), 4));
      });

      // 2) 分区地理半径（web zoneExtentRadiusM 同算法，下限 150 m）
      [1, 2, 3].forEach(function (z) {
        console.log('TEST zoneR zone' + z + ' extent=' + f(zoneExtentRadiusM(z), 1) + 'm'
          + ' heatR=' + f(zoneExtentRadiusM(z) * HEAT_RADIUS_RATIO, 1) + 'm');
      });

      // 3) 热力图层：应有几个圆、圆心落在哪个节点
      var m = maps[0], g = m.__groups;
      var heat = g.heat.getLayers();
      console.log('TEST heatCircles=' + heat.length);
      heat.forEach(function (c, i) {
        if (i % HEAT_RINGS.length === 0) {
          var ll = c.getLatLng();
          console.log('TEST heatCircle[' + i + '] center=' + f(ll.lng, 6) + ',' + f(ll.lat, 6)
            + ' radius=' + f(c.getRadius(), 1) + 'm');
        }
      });

      // 4) 精确比对：热源圆心 == 该分区进水表节点（经 G() 纠偏后的坐标），误差应为 0 m
      //    HEAT_RINGS 有 6 圈，所以第 2 个热源从下标 6 开始
      [[2, 0], [1, 6]].forEach(function (pair) {
        var z = pair[0];
        var inlet = DEVS.filter(function (d) { return d.zoneId === z && /-IN$/.test(d.deviceId); })[0];
        if (!inlet) { console.log('TEST inlet zone' + z + ' = MISSING'); return; }
        var w = devicePlacement(inlet.zoneId, inlet.deviceId);
        var gg = G(w[0], w[1]);
        var c = heat[pair[1]];
        if (!c) { console.log('TEST match zone' + z + ' = 没有对应热力圆'); return; }
        var ll = c.getLatLng();
        var dLng = Math.abs(ll.lng - gg[1]);
        var dLat = Math.abs(ll.lat - gg[0]);
        console.log('TEST match zone' + z + ' inlet=' + inlet.deviceId
          + ' heatCenter=' + f(ll.lng, 6) + ',' + f(ll.lat, 6)
          + ' inletG=' + f(gg[1], 6) + ',' + f(gg[0], 6)
          + ' diffM=' + f(Math.hypot(dLng * 96600, dLat * 110850), 3));
      });

      // 5) 声波/漏点误差圈：半径必须是真实米数（fixture 给的是 25 m）
      console.log('TEST LEAKS=' + JSON.stringify(LEAKS.map(function (x) {
        return { id: x.leakId, pipe: x.pipeSegment, errM: x.errorRadiusM };
      })));
      g.leak.getLayers().forEach(function (l, i) {
        if (typeof l.getRadius === 'function') {
          var ll = l.getLatLng();
          console.log('TEST leakCircle[' + i + '] radius=' + f(l.getRadius(), 2) + 'm center='
            + f(ll.lng, 6) + ',' + f(ll.lat, 6));
        }
      });
      console.log('TEST leakStrip=' + (document.getElementById('leakStrip1')
        ? document.getElementById('leakStrip1').innerText.replace(/\s+/g, ' ') : 'NA'));
    } catch (e) {
      console.log('TEST 断言脚本抛错: ' + e.message + '\n' + (e.stack || ''));
    }
  }, 5000);
})();
