# Wheel Accord

[![CI](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml/badge.svg)](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml)
[0.2.0 をダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.2.0) ·
[GitHub Actions](#github-actions) · [uv.lock の例](docs/lockfile.md) · [公開事例](examples/pypi/) · [English](README.md)

**同じバージョンの Python パッケージで、Linux・macOS・Windows 向けの wheel が同じ依存関係を宣言しているか調べます。**

複数の OS で使うロックファイルを作るとき、[依存関係の解決に一つの wheel のメタデータを使うことがあります](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency)。ビルドした OS によって宣言が違うと、Windows 向けの wheel がロックファイルに載っていても、必要な依存パッケージが抜けることがあります。[小さなサンプルで現象と修正方法を再現できます](examples/lock-replay/)。

Wheel Accord は、どのファイルで何が異なるのかを示し、その差が現れる環境の例を探します。公開前のビルド成果物、PyPI の公開版、`uv.lock` に記録された公開 wheel を調べられます。

[![OpenMM 8.3.1 の比較画面。macOS 向け8個には、Linux・Windows 向けの8個が宣言する2つの追加機能がありません。](docs/openmm.png)](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-cases.html)

[6件の比較レポートをダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-cases.html)し、ブラウザで開いてみてください。OpenMM 8.3.1 では16個の wheel のうち8個だけが `cuda12` と `hip6` を宣言しています。**Browse 6 releases** で 8.5.0 に切り替えると、25個すべてで宣言が一致します。[OpenMM 側の修正](https://github.com/openmm/openmm/pull/5207)は Wheel Accord の開発前に行われました。

## すぐに試す

[uv](https://docs.astral.sh/uv/) を使っている場合は、次の1行で専用の環境を作って実行できます。

```sh
uvx --from https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-0.2.0-py3-none-any.whl wheelaccord pypi openmm==8.5.0
```

Python 3.10 以降があれば、[wheelaccord.pyz](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord.pyz) だけでも動きます。実行前に [SHA-256 の一覧](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/SHA256SUMS)と照合してください。実行に必要な [packaging](https://packaging.pypa.io/) を同梱しています。

```sh
python wheelaccord.pyz pypi openmm==8.5.0
python wheelaccord.pyz pypi openmm==8.3.1 -o openmm.html
```

1行目は一致して **終了コード 0**、2行目は既知の差分があるため HTML を保存して **終了コード 1** になります。同じ名前のファイルがある場合は別の出力先を指定してください。

仮想環境に `wheelaccord` コマンドをインストールする場合は次を実行します。

```sh
python -m pip install https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-0.2.0-py3-none-any.whl
```

## 公開前の確認と PyPI の調査

```sh
wheelaccord check dist/
wheelaccord check --recursive collected-builds/ -o review.html
wheelaccord check linux/dist/ windows/dist/ macos/dist/ -o audit.json
wheelaccord pypi numpy
wheelaccord pypi numpy==2.3.2 -o summary.md
```

- `check` はオフラインで動きます。**同一プロジェクト・同一バージョンで、ファイル名の異なる wheel を2個以上**指定します。ディレクトリは直下だけを調べます。サブディレクトリも含めるには `-r` を付けます。ソース配布物は対象外です。
- `pypi` は指定した版のうち、PyPI で取り下げられていない wheel をすべて調べます。名前だけなら、対象の wheel がある安定版のうち最も新しい版を選びます。それが1個しかなくても過去の版には戻りません。CI では版を指定すると再現しやすくなります。
- 既定の出力先は標準出力です。`-o` では拡張子から JSON・Markdown・HTML を選び、`--format text|json|markdown|html` を指定するとその形式を優先します。既存のファイルは上書きしません。エラーは標準エラー出力に書きます。

| 終了コード | 結果 | 意味 |
| ---: | --- | --- |
| 0 | `agree` | 比較した wheel で、正規化後の3項目が一致しました。 |
| 0 | `preview` | オフラインで対象を列挙しました。一致の判定はしていません。 |
| 1 | `differ` | 宣言に違いがあります。比較は完了し、レポートを確認できます。 |
| 2 | 比較未完了 | 入力、ファイル数、通信、メタデータ、出力先を確認してください。 |

## uv.lock を調べる

このコマンドには **Python 3.11 以降**が必要です。まず通信せずに対象を確認します。`--only` は複数回指定できます。指定せずに `--fetch` を実行すると、対象になったすべてのプロジェクト名を PyPI に送ります。1回に比較できるのは25リリースまでです。

```sh
wheelaccord lock --preview
wheelaccord lock --fetch --only numpy -o locked.html
```

公開 PyPI 由来で、ロックファイルに複数の wheel が記載された版だけが対象です。`--fetch` を付けると、対象のファイル名とアーカイブの SHA-256 を PyPI の一覧と照合し、別途公開されたメタデータを取得してハッシュを検証します。対象の wheel 本体は取得しません。uv の起動、ロックファイルの書き換え、調査対象パッケージのインストールも行いません。

[再現手順と対象範囲](docs/lockfile.md) · [2つのパッケージを比較した HTML をダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-lock.html)

## GitHub Actions

各ビルドの成果物を集めた後、公開前にこのステップを追加します。OS ごとにディレクトリが分かれている場合は `recursive: "true"` を使います。

```yaml
- name: Compare wheel dependencies
  id: accord
  uses: AtsukiMC/wheelaccord@v0.2.0
  with:
    path: collected-builds
    recursive: "true"
```

ランナーには Python 3.10 以降、pip、Bash が必要です。Action は一時ディレクトリに[ハッシュを固定した packaging](tools/packaging.txt) を取得し、ジョブの要約に結果を書きます。`status`（`agree`、`differ`、`error`）、`wheel-count`、`group-count`、`report`（JSON のパス）、`html-report`（HTML のパス）を後続ステップで参照できます。

差分がある場合もエラー時もステップは失敗します。[差分が出てもレポートを保存する設定例](docs/actions.md)があります。通信を避けたい場合は、先に単体版を用意し、`python -I -S wheelaccord.pyz check -r collected-builds/` を使います。

## 比較の仕組みと限界

1. ファイル名・配布物の識別情報・Core Metadata を照合します。PyPI では、公開されたメタデータの SHA-256 が同じファイルの中から1件分を取得し、ハッシュを検証します。
2. `Requires-Dist`、`Provides-Extra`、`Requires-Python` を正規化します。ヘッダーの順序や重複、同じ名前の表記ゆれを吸収し、環境条件や意味を持つバージョンの桁数を保ちます。
3. 宣言が一致する wheel をまとめ、各項目がどのグループにあるかを示します。可能な場合は、同じ仮想の CPython 環境を2グループに当てはめて差の例を示します。

**差分が出たら、内容を確認してください。** 同じ意味の条件式でも、書き方によって差分が出ます。一致した場合も、必要なビルドが揃っているか、ネイティブライブラリが動くか、依存関係を最後まで解決できるかは別途確認が必要です。[単一リリース用の JSON スキーマ](docs/report.schema.json)と[ロックファイル用のスキーマ](docs/lock.schema.json)を用意しています。

[PyPI の1,000プロジェクトを調べた記録](study/)では、複数の wheel があった213リリースのうち、158件でメタデータのハッシュが異なりました。正規化した3項目が異なったのは11件で、試した環境では有効な依存関係に変化はありませんでした。[213件すべてを検索できる HTML](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-study.html)も公開しています。

## 差分が見つかったら

ビルドした OS に合わせて依存パッケージを決めている箇所がないか確認します。条件を環境マーカーで表せる場合は、すべての wheel に同じ宣言を入れ、インストール先で必要なものを選べるようにします。

```toml
[project]
dependencies = [
  "wa-linux-addon==1.0; sys_platform == 'linux'",
  "wa-win-addon==1.0; sys_platform == 'win32'",
]
```

パッケージ名は[再現用のサンプル](examples/lock-replay/)のものです。マーカーで表せない違いもあるため、意図した仕様を確かめてから修正してください。

[比較規則](docs/comparison.md) · [セキュリティ](SECURITY.md) · [開発への参加](CONTRIBUTING.md) · [変更履歴](CHANGELOG.md) · [MIT ライセンス](LICENSE)
