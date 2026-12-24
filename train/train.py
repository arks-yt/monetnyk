"""Train a small nominal classifier on the hand-checked crops; export ONNX."""
import json, os, random
import cv2, numpy as np, torch, torch.nn as nn
from torchvision import models

random.seed(1); np.random.seed(1); torch.manual_seed(1)
SIZE = 160
MEAN = np.array([0.485, 0.456, 0.406], np.float32); STD = np.array([0.229, 0.224, 0.225], np.float32)
yy, xx = np.mgrid[:SIZE, :SIZE]
OUTSIDE = (xx - SIZE / 2 + .5) ** 2 + (yy - SIZE / 2 + .5) ** 2 > (SIZE / 2) ** 2

def tensor(img):
    img = img.copy(); img[OUTSIDE] = 128
    x = (cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255 - MEAN) / STD
    return torch.from_numpy(x.transpose(2, 0, 1).copy())

def augment(img):
    u = random.uniform; h = img.shape[0]; c = (h / 2, h / 2)
    m = cv2.getRotationMatrix2D(c, u(0, 360), u(0.9, 1.1)); m[:, 2] += (u(-.04, .04) * h, u(-.04, .04) * h)
    img = cv2.warpAffine(img, m, (h, h), borderMode=cv2.BORDER_REPLICATE)
    src = np.float32([[0, 0], [h, 0], [h, h], [0, h]])
    dst = src + np.float32([[u(-.08, .08) * h, u(-.08, .08) * h] for _ in range(4)])
    img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (h, h), borderMode=cv2.BORDER_REPLICATE)
    img = cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)
    img = img * u(.45, 1.45) + u(-30, 30)                          # exposure
    img *= np.array([u(.82, 1.18), u(.9, 1.1), u(.82, 1.18)], np.float32)  # white balance
    if random.random() < .5:                                        # uneven light / glare
        gx, gy = u(0, SIZE), u(0, SIZE)
        g = np.exp(-(((np.arange(SIZE)[None, :] - gx) ** 2 + (np.arange(SIZE)[:, None] - gy) ** 2) / (2 * u(15, 60) ** 2)))
        img += (g * u(-90, 130))[..., None].astype(np.float32)
    img = np.clip(img, 0, 255).astype(np.uint8)
    if random.random() < .4: img = cv2.GaussianBlur(img, (0, 0), u(.4, 1.8))
    if random.random() < .4:
        s = random.randint(56, 120); img = cv2.resize(cv2.resize(img, (s, s)), (SIZE, SIZE))
    if random.random() < .5: img = np.clip(img + np.random.normal(0, u(2, 14), img.shape), 0, 255).astype(np.uint8)
    if random.random() < .5:
        img = cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, random.randint(30, 85)])[1], 1)
    return img

index = {}
for n in os.listdir("data"):
    if os.path.isdir("data/" + n) and n != "sheets":
        for f in os.listdir("data/" + n): index[f[:-4]] = f"data/{n}/{f}"

for f in os.listdir("data2/crops"): index[f[:-4]] = f"data2/crops/{f}"

labels, train, test = [], [], []
for line in open("train/selected.txt"):
    name, ids = line.split(":"); cls = len(labels); labels.append(name)
    paths = [index[i if i in index else f"{name}-{i}"] for i in ids.split()]
    # hold out whole source images so both crops of one picture stay together
    groups = sorted({p.rsplit("-", 1)[0] for p in paths}); random.shuffle(groups)
    held = set(groups[: max(1, len(groups) // 4)] if len(groups) >= 5 else [])
    for p in paths:
        (test if p.rsplit("-", 1)[0] in held else train).append((cv2.imread(p), cls))

by_class = [[img for img, c in train if c == k] for k in range(len(labels))]
net = models.mobilenet_v3_small(weights=models.MobileNet_V3_Small_Weights.IMAGENET1K_V1)
net.classifier[3] = nn.Linear(net.classifier[3].in_features, len(labels))
for p in net.features[:4].parameters(): p.requires_grad = False
opt = torch.optim.AdamW([p for p in net.parameters() if p.requires_grad], lr=8e-4, weight_decay=.05)
EPOCHS, PER_CLASS, BATCH = 30, 64, 32
sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1.5e-3, total_steps=EPOCHS * (PER_CLASS * len(labels) // BATCH))
lossf = nn.CrossEntropyLoss(label_smoothing=.05)

def evaluate(items):
    net.eval(); res = []
    with torch.no_grad():
        for img, c in items:
            p = net(tensor(cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA))[None]).softmax(1)[0]
            res.append((labels[c], labels[int(p.argmax())], float(p.max())))
    return res

for epoch in range(EPOCHS):
    net.train()
    for p in net.features[:4].modules(): p.eval()
    order = [k for k in range(len(labels)) for _ in range(PER_CLASS)]; random.shuffle(order)
    total = 0
    for i in range(0, len(order) - BATCH + 1, BATCH):
        ks = order[i:i + BATCH]
        x = torch.stack([tensor(augment(random.choice(by_class[k]))) for k in ks])
        loss = lossf(net(x), torch.tensor(ks)); opt.zero_grad(); loss.backward(); opt.step(); sched.step(); total += float(loss)
    print(f"epoch {epoch + 1}/{EPOCHS} loss {total / (len(order) // BATCH):.3f}", flush=True)

clean = evaluate(test)
hard = evaluate([(augment(img), c) for img, c in test for _ in range(20)])
report = {
    "train_images": len(train), "test_images": len(test),
    "test_correct": sum(a == b for a, b, _ in clean),
    "test_distorted_accuracy": round(sum(a == b for a, b, _ in hard) / len(hard), 3),
    "test_detail": clean,
    "not_tested": [l for k, l in enumerate(labels) if not any(c == k for _, c in test)],
}
os.makedirs("model", exist_ok=True)
net.eval()
torch.onnx.export(net, torch.zeros(1, 3, SIZE, SIZE), "model/nominal.onnx", input_names=["image"], output_names=["logits"], dynamo=False)
json.dump({"labels": labels, "size": SIZE, "mean": MEAN.tolist(), "std": STD.tolist(), "outside_circle": 128}, open("model/meta.json", "w"))
json.dump(report, open("model/report.json", "w"), indent=1)
print(json.dumps(report, indent=1))
