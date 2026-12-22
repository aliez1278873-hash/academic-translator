"""Compare the four warning pages on T6 and R2 using the same caption inputs."""
import sys
from r2_desktop import ROOT, OUT, load, replay, enter, save, capture, sync_playwright
from r2_legacy import reader, snapshot, pixels, ready
from verify_display_math_desktop import set_zoom

CAPTIONS = {
    'Figure 1. Training error': '图1 在 CIFAR-10 上，20 层与 56 层普通网络的训练误差（左）和测试误差（右）。较深网络的训练与测试误差均更高。图4展示了 ImageNet 上的类似现象。',
    'Figure 3. Example network': '图3 ImageNet 网络架构示例。左侧为参考模型 VGG-19 [40]，计算量为196亿次浮点运算。中间为34层普通网络，右侧为34层残差网络，两者计算量均为36亿次浮点运算。虚线捷径用于增加维度。更多细节与变体见表1。',
    'Table 1. Architectures': '表1 ImageNet 网络结构。括号中为构建块及其堆叠次数，另见图5。在 conv3_1、conv4_1 和 conv5_1 处以步长 2 下采样。',
    'Figure 4. Training on': '图4 ImageNet 训练过程。细线为训练误差，粗线为中心裁剪的验证误差。左侧为18层和34层普通网络。右侧为18层和34层残差网络，参数量与对应普通网络相同。',
    'Figure 6. Training on': '图6 CIFAR-10 训练过程。虚线为训练误差，粗线为测试误差。左侧普通网络中 plain-110 的误差超过60%，未显示。中间为残差网络，右侧为110层和1202层残差网络。',
    'Figure 7. Standard deviations': '图7 各层响应的标准差。响应为每个3 [[F0]] 3层经批归一化后、非线性变换前的输出。上图按原始顺序，下图按响应降序排列。',
}
REGIONS = {
    1: [('fig',307,195,546,300), ('fig',50,694.5,286,714)],
    4: [('fig',48,72,287,628)],
    5: [('table',124,71,471,220), ('fig',50,250,545,386)],
    8: [('fig',98,72,535,169), ('fig',60,208,278,325)],
}
EXPECT = {1: 1, 4: 1, 5: 2, 8: 2}


def check(q, n, sheet, a):
    captions = [s for s in a['segments'] if s['block']['text'].startswith(tuple(CAPTIONS))]
    assert len(captions) == EXPECT[n], n
    assert all(s['display']['text'].startswith(('图','表')) for s in captions)
    assert not a['notice'] and not a['overflow'] and not a['issues']
    data = pixels(sheet, REGIONS[n])
    print('pixels',data,flush=True)
    assert all(r['ink'] and not r['changed'] and not r['overlay'] for r in data)
    if n == 8:
        assert all(s['block'].get('figureEdge') for s in captions)
    return data


def main(tag):
    out = OUT/tag
    out.mkdir(exist_ok=False)
    with sync_playwright() as pw:
        for name, folder in [('old',ROOT/'run-tmp/attention-T6/final'), ('final',OUT/'final')]:
            with reader(pw, folder/'win-unpacked/学术文献翻译工具.exe') as q:
                replay(q, [('cap','R',0,k,v) for k,v in CAPTIONS.items()])
                load(q,'R')
                for n in REGIONS:
                    enter(q,n)
                    for zoom in (['fit'] if name == 'old' else ['fit',1,2]):
                        if zoom != 'fit':
                            set_zoom(q,n,zoom)
                        s = ready(q,n)
                        s.evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
                        q.wait_for_timeout(400)
                        stem = out/f'{name}-{n}-{zoom}'
                        a = snapshot(q,n,s)
                        save(stem.with_suffix('.json'),a)
                        print(name,n,zoom,len(a['issues']),len(a['overflow']),flush=True)
                        capture(q,stem.with_suffix('.png'))
                        if name == 'final':
                            save(out/(stem.name+'-pixels.json'),check(q,n,s,a))
                        else:
                            assert a['notice'] and (a['issues'] or a['overflow'])
                    if name == 'final':
                        q.get_by_role('button',name='适合双栏',exact=True).click()
                        q.wait_for_timeout(500)


if __name__ == '__main__':
    main(sys.argv[1])
