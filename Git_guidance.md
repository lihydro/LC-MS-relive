多人协作时，Git 的核心思路是：**各自在本地提交，通过远程仓库同步**。下面按你问的三个场景分别说明。

---

## 一、你如何上传单个改动

假设你只改了一个文件，比如 `HTML/root.py`。

### 1. 先确认当前状态

```bash
git status
```

会看到类似：

```
modified:   HTML/root.py
```

### 2. 只添加这一个文件

```bash
git add HTML/root.py
```

**不要**用 `git add -A` 或 `git add .`，否则会把其他不想提交的改动也加进去。

### 3. 提交

```bash
git commit -m "fix: 修改 root.py 中的 xxx 逻辑"
```

### 4. 推送到远程

```bash
git push origin main
```

如果远程分支不叫 `main`，换成实际分支名，比如 `master` 或 `dev`。

### 5. 如果推送被拒绝

说明远程有你本地没有的新提交，先拉取再推：

```bash
git pull origin main --rebase
git push origin main
```

`--rebase` 会把你的提交“挪到”对方提交之后，历史更干净。

---

## 二、对方首次如何拉取项目

### 方式一：用 HTTPS（最简单）

```bash
git clone https://github.com/用户名/仓库名.git
cd 仓库名
```

### 方式二：用 SSH（推荐，不用每次输密码）

先配置 SSH key，然后：

```bash
git clone git@github.com:用户名/仓库名.git
cd 仓库名
```

### 克隆后检查

```bash
git branch -a        # 查看所有分支
git remote -v        # 查看远程地址
git log --oneline -5 # 查看最近提交
```

如果项目有多个分支，对方可以切换：

```bash
git checkout dev
```

---

## 三、对方后续如何拉取你的新改动

### 场景 A：对方没有本地改动，直接拉取

```bash
git pull origin main
```

等价于：

```bash
git fetch origin
git merge origin/main
```

### 场景 B：对方有本地改动，但还没提交

先暂存：

```bash
git stash
git pull origin main
git stash pop
```

### 场景 C：对方有本地提交，想保持历史整洁

```bash
git pull origin main --rebase
```

### 场景 D：只想拉取，不想自动合并

```bash
git fetch origin
git log origin/main --oneline -5   # 看看远程有什么新东西
git merge origin/main              # 确认后再合并
```

---

## 四、完整协作流程示例

假设你和对方都在 `main` 分支上工作。

### 你这边：

```bash
git pull origin main --rebase        # 先同步最新
# 修改 HTML/root.py
git add HTML/root.py
git commit -m "fix: 修改 root.py"
git push origin main
```

### 对方那边：

```bash
git pull origin main --rebase        # 拉取你的改动
# 继续自己的工作
```

---

## 五、几个关键原则

| 原则 | 说明 |
|------|------|
| 提交前先 pull | 避免推送被拒绝 |
| 只 add 需要的文件 | 不要无脑 `git add -A` |
| 提交信息写清楚 | 方便对方理解改了什么 |
| 推送前先 pull --rebase | 历史更干净，减少冲突 |
| 冲突时手动解决 | 编辑冲突文件，然后 `git add` + `git commit` |
| 不要强推公共分支 | `git push -f` 会覆盖对方提交，除非你确定 |

---

## 六、如果遇到冲突

拉取时出现：

```
CONFLICT (content): Merge conflict in HTML/root.py
```

打开文件，会看到：

```
<<<<<<< HEAD
你的代码
=======
对方的代码
>>>>>>> origin/main
```

手动改成你想要的结果，然后：

```bash
git add HTML/root.py
git commit -m "resolve conflict"
git push origin main
```

---

## 七、一句话总结

- **上传单个改动**：`git add 单个文件` → `git commit` → `git push`。
- **对方首次拉取**：`git clone 仓库地址`。
- **对方后续拉取**：`git pull origin main`，有本地改动就 `--rebase` 或先 `stash`。